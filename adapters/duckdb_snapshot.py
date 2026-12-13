"""Profile local DuckDB tables and freeze a bounded delivery without modifying the source."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp

from adapters.duckdb_analytics import connect, quote
from harness.contracts import identifier


def schema(db: duckdb.DuckDBPyConnection, table: str) -> dict[str, str]:
    """Accept only local base tables. Never execute a discovered view while profiling."""
    rows = db.execute(
        """SELECT c.column_name, c.data_type FROM information_schema.columns c
        JOIN information_schema.tables t USING(table_catalog,table_schema,table_name)
        WHERE table_catalog=current_database() AND table_schema='main'
        AND table_name=? AND table_type='BASE TABLE' ORDER BY ordinal_position""",
        [table],
    ).fetchall()
    if not rows:
        raise ValueError(f"Expected a local base table: {table}")
    return {name: ("BIGINT" if kind in {"SMALLINT", "TINYINT", "INTEGER"} else kind) for name, kind in rows}


def profile(path: Path) -> dict:
    """Report key candidates and declared view expressions as proposals, never approvals."""
    tables: dict[str, dict] = {}
    views: dict[str, dict] = {}
    with connect(path, read_only=True) as db:
        db.begin()
        for (table,) in db.execute(
            "SELECT table_name FROM duckdb_tables() WHERE schema_name='main' AND NOT internal ORDER BY 1"
        ).fetchall():
            cols = schema(db, table)
            counts = ", ".join(f"count({quote(c)}), count(distinct {quote(c)})" for c in cols)
            row = db.execute(f"SELECT count(*), {counts} FROM main.{quote(table)}").fetchall()[0]
            fields = {
                c: dict(type=kind, nulls=row[0] - row[1 + 2 * i], distinct=row[2 + 2 * i])
                for i, (c, kind) in enumerate(cols.items())
            }
            tables[table] = dict(
                rows=row[0], columns=fields, keys=[c for c, f in fields.items() if row[0] and f["distinct"] == row[0]]
            )
        for name, sql in db.execute(
            "SELECT view_name, sql FROM duckdb_views() WHERE schema_name='main' AND NOT internal ORDER BY 1"
        ).fetchall():
            # Parse catalog text only. A CTE alias is not a separate upstream product.
            try:
                node = sqlglot.parse_one(sql, read="duckdb").expression
                aliases = {cte.alias for cte in node.find_all(exp.CTE)}
                sources = sorted({t.name for t in node.find_all(exp.Table)} - aliases)
                formulas = [term.sql(dialect="duckdb") for term in node.find_all(exp.AggFunc)]
            except sqlglot.errors.SqlglotError:
                sources, formulas = [], []
            views[name] = dict(sql=sql, sources=sources, aggregates=formulas)
        links = []
        for table, info in tables.items():
            for field in info["columns"]:
                if not field.endswith("_id"):
                    continue
                for other, target in tables.items():
                    if (
                        other != table
                        and field in target["keys"]
                        and info["columns"][field]["type"] == target["columns"][field]["type"]
                    ):
                        key = quote(field)
                        missing = db.execute(
                            f"SELECT count(*) FROM main.{quote(table)} a ANTI JOIN main.{quote(other)} b ON a.{key}=b.{key}"
                        ).fetchall()[0][0]
                        links.append(dict(source=table, field=field, target=other, unmatched=missing))
    return dict(tables=tables, views=views, proposals=links)


@dataclass(frozen=True)
class Snapshot:
    """Supply the existing immutable release interface with a read-only table snapshot."""

    path: Path
    table: str
    columns: dict[str, str]
    key: list[str]
    limit: int

    @property
    def name(self) -> str:
        """Use the reader's CSV wire format inside the release, without an author file."""
        return identifier(self.table) + ".csv"

    def read_bytes(self) -> bytes:
        """Freeze deterministic key order and reject nulls, schema changes and oversized deliveries."""
        with connect(self.path, read_only=True) as db:
            db.begin()
            if list(schema(db, self.table).items()) != list(self.columns.items()):
                raise ValueError("DuckDB schema changed. Review the product contract")
            db.execute(f"SELECT * FROM main.{quote(self.table)} ORDER BY {', '.join(map(quote, self.key))}")
            buffer = StringIO()
            writer = csv.writer(buffer, lineterminator="\r\n")
            writer.writerow(self.columns)
            size = len(buffer.getvalue().encode())
            while batch := db.fetchmany(256):
                for row in batch:
                    if any(v is None for v in row):
                        raise ValueError("Resolve nulls before adopting this immutable product")
                    start = buffer.tell()
                    writer.writerow(row)
                    buffer.seek(start)
                    size += len(buffer.read().encode())
                    if size > self.limit:
                        raise ValueError("Snapshot exceeds max_input_bytes")
            data = buffer.getvalue().encode()
            if len(data) > self.limit:
                raise ValueError("Snapshot exceeds max_input_bytes")
            return data
