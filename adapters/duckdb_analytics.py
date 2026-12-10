"""Compile model SQL and execute analytical warehouse operations in DuckDB."""

from __future__ import annotations

import fcntl
import os
import typing
from collections.abc import Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from pipelines.common.errors import QualityError

# Candidate SQL has a small analytical vocabulary. Unknown/dynamic functions
# cannot open another relation, change session settings, or mutate a sequence.
ANALYTICAL_FUNCTIONS = frozenset(
    """
    ABS AND ANY_VALUE APPROX_DISTINCT ARG_MAX ARG_MIN AVG BOOL_AND BOOL_OR CASE CAST
    CEIL COALESCE CONCAT CONCAT_WS COUNT COUNT_IF CURRENT_DATE DATE DATE_ADD
    DATE_DIFF DATE_SUB DATE_TRUNC DENSE_RANK EXTRACT FIRST FIRST_VALUE FLOOR
    GREATEST IF LAG LAST LAST_VALUE LEAD LEAST LENGTH LOGICAL_AND LOGICAL_OR
    LOWER MAX MEDIAN MIN MOD MONTH NULLIF OR RANK ROUND ROW_NUMBER STRFTIME
    SUBSTRING SUM TIME_TO_STR TIMESTAMP_TRUNC TRIM TRY_CAST UPPER YEAR
""".split()
)


def model_guidance() -> str:
    """Dialect and model shape for DuckDB transformations."""
    return (
        "Use one DuckDB SELECT per declared model, reading its immediate predecessor. "
        "Begin each file with a -- comment explaining its purpose. Put each major clause and each of multiple SELECT targets on its own line, indenting targets by four spaces. Trusted preserves declared column order. For immutable keys select distinct facts; for corrections select the winning row per key by descending revision then source update time. Refined implements the "
        "approved intent with the exact declared output schema. Cast aggregates "
        "when needed: SUM of BIGINT produces HUGEINT."
    )


def quote(name: str) -> str:
    """Escape an identifier for use in a DuckDB query."""
    return '"' + name.replace('"', '""') + '"'


def checked_select(text: str, output: str, expected: str | Iterable[str]) -> str:
    """Validate the model as a restricted DuckDB query."""
    statements = sqlglot.parse(text, read="duckdb")
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError(f"{output} must be a single SELECT")
    query = statements[0]
    if query.find(exp.Into) or any(w.args.get("recursive") for w in query.find_all(exp.With)):
        raise ValueError(f"{output} requires a read-only, nonrecursive query")
    for function in query.find_all(exp.Func):
        name = function.name.upper() if isinstance(function, exp.Anonymous) else function.sql_name()
        if name not in ANALYTICAL_FUNCTIONS:
            raise ValueError(f"{output} uses an unsupported function: {name}")
    tables = [
        source
        for scope in traverse_scope(query)
        for _, source in scope.selected_sources.values()
        if isinstance(source, exp.Table)
    ]
    allowed = {expected} if isinstance(expected, str) else set(expected)
    if (
        not tables
        or any(table.name not in allowed for table in tables)
        or any(
            table.db or table.catalog or not isinstance(table.this, exp.Identifier)
            for table in query.find_all(exp.Table)
        )
    ):
        raise ValueError(f"{output} must read only {', '.join(sorted(allowed))}")
    # Execute the same parsed statement used to check dependencies.
    return query.sql(dialect="duckdb", comments=False)


@contextmanager
def connect(db: str | Path, *, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
    """Hold the warehouse gate until the restricted DuckDB connection closes."""
    with ExitStack() as stack:
        if str(db) != ":memory:":
            gate = Path(str(Path(db).resolve()) + ".product.lock")
            descriptor = os.open(gate, os.O_RDONLY | os.O_CREAT, 0o666)
            stack.callback(os.close, descriptor)
            fcntl.flock(descriptor, fcntl.LOCK_SH if read_only else fcntl.LOCK_EX)
        connection = duckdb.connect(
            str(db),
            read_only=read_only,
            config={
                "enable_external_access": "false",
                "threads": "1",
                "memory_limit": "256MB",
                "allow_unsigned_extensions": "false",
                "lock_configuration": "true",
            },
        )
        stack.callback(connection.close)
        yield connection


def scalar(con: duckdb.DuckDBPyConnection, sql: str) -> typing.Any:
    """Return the first column of a single-result query."""
    row = con.execute(sql).fetchone()
    assert row is not None
    return row[0]


def schema(con: duckdb.DuckDBPyConnection, table: str, columns: Mapping[str, str]) -> None:
    """Compare the query result's columns and types with the declaration."""
    actual = [(r[0], r[1]) for r in con.execute(f"DESCRIBE {table}").fetchall()]
    if actual != list(columns.items()):
        raise QualityError(
            f"{table} schema differs from approved columns and types: {actual}",
            "output_schema",
            expected=list(columns.items()),
            actual=actual,
            measure="Column schema",
        )


def count_rows(con: duckdb.DuckDBPyConnection, table: str) -> int:
    """Count rows in the supplied relation."""
    return scalar(con, f"SELECT count(*) FROM {table}")


def different(con: duckdb.DuckDBPyConnection, left: str, right: str) -> bool:
    # EXCEPT ALL preserves duplicates, so counts and values are checked together.
    """Compare multisets in both directions, retaining duplicate counts."""
    return scalar(
        con,
        f"""SELECT EXISTS(
        (SELECT * FROM {left} EXCEPT ALL SELECT * FROM {right})
        UNION ALL
        (SELECT * FROM {right} EXCEPT ALL SELECT * FROM {left}))""",
    )


def duplicate_key(con: duckdb.DuckDBPyConnection, table: str, key: Iterable[str]) -> bool:
    """Detect repeated records at the declared business grain."""
    group = ", ".join(quote(c) for c in key)
    return scalar(con, f"SELECT EXISTS(SELECT 1 FROM {table} GROUP BY {group} HAVING count(*) > 1)")


def verify_output(
    con: duckdb.DuckDBPyConnection,
    table: str,
    output: dict[str, typing.Any],
    required: typing.Collection[str] | None = None,
) -> int:
    """Check the refined relation against its declared output constraints."""
    columns = output["columns"]
    schema(con, table, columns)
    nulls = " OR ".join(f"{quote(column)} IS NULL" for column in (columns if required is None else required))
    if nulls and scalar(con, f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {nulls})"):
        raise QualityError(
            f"Required output is null in {table}",
            "output_null",
            measure="Rows with required nulls",
            expected=0,
            actual=count_rows(con, f"(SELECT 1 FROM {table} WHERE {nulls})"),
        )
    if duplicate_key(con, table, output["key"]):
        keys = ", ".join(quote(column) for column in output["key"])
        bad_keys = count_rows(con, f"(SELECT 1 FROM {table} GROUP BY {keys} HAVING count(*) > 1)")
        raise QualityError(
            f"{table} has multiple rows for an output key",
            "output_grain",
            measure="Duplicate output keys",
            expected=0,
            actual=bad_keys,
        )
    return count_rows(con, table)


def reconcile_publication(database: str | Path, runs: list[dict[str, Any]]) -> None:
    """Reconcile journal claims with a single read-only snapshot of the target."""
    if not runs:
        return
    try:
        with connect(database, read_only=True) as reader:
            reader.begin()
            exists = scalar(
                reader,
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema='main' AND table_name='pipeline_publications'",
            )
            markers = {}
            if exists:
                markers = dict(
                    reader.execute(
                        "SELECT run_id::VARCHAR, pipeline_id FROM main.pipeline_publications "
                        "WHERE run_id IN (SELECT TRY_CAST(unnest(?) AS UUID))",
                        [[run["run"] for run in runs]],
                    ).fetchall()
                )
            layers = {}
            if scalar(
                reader,
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema='watermark_state' AND table_name='stages'",
            ):
                records = reader.execute(
                    "SELECT run_id::VARCHAR, product, stage, json_extract_string(result, '$.publication') "
                    "FROM watermark_state.stages WHERE run_id IN (SELECT TRY_CAST(unnest(?) AS UUID))",
                    [[run["run"] for run in runs]],
                ).fetchall()
                layers = {(run_id, product, stage): status for run_id, product, stage, status in records}
    except (OSError, duckdb.Error):
        for run in runs:
            run.update(publication="unconfirmed", evidence="Publication marker unavailable")
        return

    for run in runs:
        run_id = run["run"]
        if run_id in markers and (run["pipeline"] is None or run["pipeline"] == markers[run_id]):
            run.update(publication="committed", evidence="DuckDB transaction marker")
        elif layers.get((run_id, run["pipeline"], "refined")) == "superseded":
            run.update(publication="superseded", evidence="A newer refined delivery was already visible")
        elif (
            run["last_event"] == "layer_committed"
            and layers.get((run_id, run["pipeline"], run["last_stage"])) == "pending"
        ):
            run.update(publication="pending", evidence="DuckDB layer committed, awaiting refined publication")
        elif run["last_event"] == "failed" and run["publication"] == "not_committed":
            run["evidence"] = "Delivery failed without a committed publication marker"
        else:
            # The delivery could still be in progress at the time of this snapshot.
            run.update(publication="unconfirmed", evidence="No committed publication marker observed")
