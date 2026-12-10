"""Bounded source data previews for the local Watermark Console."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import typing
from collections.abc import Iterator
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.duckdb_analytics import quote
from harness.metadata import parse_yaml
from pipelines.common.release import CATALOG

ROWS = 40
COLUMNS = 48
CHARS = 240
TEXT_BYTES = 256 * 1024
SQLITE_SNAPSHOT_BYTES = 32 * 1024 * 1024


def _sqlite_reader(path: Path) -> closing[sqlite3.Connection]:
    """Open a read-only SQLite connection for bounded preview queries."""
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    connection.execute("PRAGMA trusted_schema=OFF")
    connection.execute("PRAGMA query_only=ON")
    connection.execute("BEGIN")
    return closing(connection)


_T = typing.TypeVar("_T")


def _cell(value: _T) -> _T | str:
    """Clip long text values before returning them to the viewer."""
    return value[:CHARS] + "…" if isinstance(value, str) and len(value) > CHARS else value


def _sqlite(path: Path, table: str | None, preferred: str | None) -> dict[str, typing.Any]:
    """List source tables or sample one selected SQLite table."""
    with _sqlite_reader(path) as db:
        tables = [
            name
            for (name,) in db.execute(
                "SELECT name FROM pragma_table_list WHERE schema='main' AND type='table' "
                "AND substr(name,1,7)!='sqlite_' ORDER BY name"
            )
        ]
        table = table or (preferred if preferred in tables else next(iter(tables), ""))
        if not table:
            return dict(tables=[], message="No ordinary tables in this source.")
        if table not in tables:
            raise ValueError("Unknown source table")
        columns = [
            r[0] for r in db.execute("SELECT name FROM pragma_table_info(?) ORDER BY cid LIMIT ?", (table, COLUMNS + 1))
        ]
        fields = []
        for name in columns[:COLUMNS]:
            col = quote(name)
            fields.append(
                f"CASE typeof({col}) WHEN 'blob' THEN '['||length({col})||' bytes]' "
                f"WHEN 'text' THEN substr({col},1,{CHARS + 1}) ELSE {col} END"
            )
        rows = db.execute(f"SELECT {', '.join(fields)} FROM main.{quote(table)} LIMIT ?", (ROWS + 1,)).fetchall()
        return dict(
            tables=tables,
            table=table,
            columns=columns[:COLUMNS],
            rows=[[_cell(value) for value in row] for row in rows[:ROWS]],
            more=len(rows) > ROWS or len(columns) > COLUMNS,
        )


def _text(contents: bytes, kind: str) -> dict[str, object]:
    """Decode a bounded prefix and report whether the preview was truncated."""
    truncated = len(contents) > TEXT_BYTES
    if truncated:
        # A partial final record must never look like a source row.
        contents = contents[:TEXT_BYTES].rsplit(b"\n", 1)[0] if b"\n" in contents[:TEXT_BYTES] else b""
    stream = io.StringIO(contents.decode("utf-8-sig"), newline="")
    records: Iterator[list[str]]
    if kind == "csv":
        records = csv.reader(stream, strict=True)
        columns = next(records, [])
    else:
        columns = ["Message"]
        records = ([line.rstrip()] for line in stream if line.strip())
    rows: list[list[str]] = []
    try:
        for row in records:
            if len(rows) == ROWS:
                truncated = True
                break
            rows.append([_cell(value) for value in row[:COLUMNS]])
    except csv.Error:
        if not truncated:
            raise
    return dict(columns=columns[:COLUMNS], rows=rows, more=truncated or len(columns) > COLUMNS)


def _kind(name: str) -> str:
    """Classify an input file from its extension."""
    suffix = Path(name).suffix.lower()
    if suffix in {".sqlite", ".sqlite3", ".db"}:
        return "sqlite"
    if suffix == ".csv":
        return "csv"
    if suffix in {".ndjson", ".jsonl"}:
        return "pubsub"
    raise ValueError("Source preview supports CSV, SQLite and NDJSON")


@lru_cache(maxsize=32)
def _source_definition(text: str) -> dict[str, typing.Any]:
    """Extract the source declaration from a contract preview."""
    return parse_yaml(text)["source"]


def preview(
    data: Path | None, explicit: typing.Iterable[Path], selected: str | None, table: str | None
) -> dict[str, typing.Any]:
    """Resolve a browser selection through the active releases or launcher-supplied files."""
    entries: dict[str, tuple[str, str, str | None, Path | None, str | None]] = {}
    catalog = data / CATALOG if data else None
    if data is not None and catalog is not None and catalog.is_file():
        with _sqlite_reader(catalog) as db:
            # Read metadata and a selected payload separately. Listing a source never copies its input.
            for dag, rid, manifest in db.execute(
                "SELECT a.dag,r.id,r.manifest FROM active a JOIN releases r ON r.id=a.release_id ORDER BY a.dag"
            ):
                package = json.loads(manifest)
                name, product = package["input_name"], package["pipeline"]
                if dag != product + "_raw" or Path(name).name != name or name in {"", ".", ".."}:
                    continue
                source = _source_definition(package["files"][f"contracts/{product}/contract.yaml"])
                live = package.get("input_mode") == "sqlite_outbox"
                entries["product:" + product] = (
                    f"{product} · {name}",
                    source["kind"],
                    source.get("table"),
                    data / "sources" / name if live else None,
                    rid,
                )
    for explicit_path in explicit:
        key = "file:" + explicit_path.name
        if key in entries:
            raise ValueError("Explicit input filenames must be unique")
        entries[key] = (explicit_path.name, _kind(explicit_path.name), None, explicit_path, None)
    result = dict(
        sources=[[key, value[0]] for key, value in entries.items()],
        source=selected,
        tables=[],
        table="",
        columns=[],
        rows=[],
        more=False,
    )
    if not entries:
        return dict(result, message="No sources registered. Start a scheduled product or launch with --source FILE.")
    selected = selected or next(iter(entries))
    if selected not in entries:
        if selected.startswith(("product:", "file:")):
            return dict(result, message="Selected source is no longer active. Choose another source.")
        raise ValueError("Unknown data source")
    label, kind, preferred, path, rid = entries[selected]
    result.update(source=selected, kind=kind, origin="Current source" if path else "Verified release input")
    try:
        if path:
            if path.is_symlink() or not path.is_file():
                return dict(result, message="Source unavailable. Waiting for it to return.")
            if kind == "sqlite":
                return dict(result, **_sqlite(path, table, preferred))
            with path.open("rb") as stream:
                contents = stream.read(TEXT_BYTES + 1)
        else:
            assert catalog is not None
            limit = SQLITE_SNAPSHOT_BYTES if kind == "sqlite" else TEXT_BYTES
            with _sqlite_reader(catalog) as db:
                contents = db.execute("SELECT substr(input,1,?) FROM releases WHERE id=?", (limit + 1, rid)).fetchone()[
                    0
                ]
            if kind == "sqlite":
                if len(contents) > limit:
                    return dict(result, message="Snapshot exceeds 32 MiB. Open its source using --source FILE.")
                with TemporaryDirectory() as folder:
                    snapshot = Path(folder) / "source.sqlite"
                    snapshot.write_bytes(contents)
                    return dict(result, **_sqlite(snapshot, table, preferred))
        return dict(result, **_text(contents, kind))
    except (OSError, sqlite3.Error, UnicodeError, csv.Error) as exc:
        return dict(result, message=f"Source unavailable: {exc}")
