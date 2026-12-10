"""Retain a logical snapshot of one ordinary local SQLite table."""

from __future__ import annotations

import base64
import json
import sqlite3
import typing
from contextlib import closing
from pathlib import Path

from pipelines.common.records import Cell, InputError, check_header, typed_row


def encode_cell(value: bytes) -> dict[str, str]:
    # Preserve invalid blob input for diagnostics. None of the contract types is a blob.
    """Preserve SQLite blob values when serializing a captured row."""
    return {"blob_base64": base64.b64encode(value).decode("ascii")}


def capture(path: Path, table: str) -> bytes:
    """Freeze the selected SQLite table into a replayable payload."""
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        reader.execute("PRAGMA trusted_schema=OFF")
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        definition = reader.execute("SELECT type, sql FROM main.sqlite_master WHERE name=?", (table,)).fetchone()
        if (
            not definition
            or definition[0] != "table"
            or not definition[1]
            or definition[1].upper().startswith("CREATE VIRTUAL TABLE")
        ):
            raise InputError("SQLite source must be an ordinary table", "sqlite_table")
        quoted = '"' + table.replace('"', '""') + '"'
        records = reader.execute(f"SELECT * FROM main.{quoted}")
        # NDJSON keeps malformed source values available in the landed snapshot.
        payload = bytearray((json.dumps([c[0] for c in records.description]) + "\n").encode())
        for record in records:
            payload.extend((json.dumps(record, default=encode_cell) + "\n").encode())
        return bytes(payload)


def rows(
    payload: bytes, columns: dict[str, str], optional: typing.Collection[str] = ()
) -> typing.Iterator[tuple[Cell, ...]]:
    """Decode a frozen SQLite snapshot using the declared column types."""
    lines = iter(payload.splitlines())
    header = json.loads(next(lines))
    check_header(header, columns)
    for number, line in enumerate(lines, 1):
        yield typed_row(dict(zip(header, json.loads(line))), columns, number, optional)
