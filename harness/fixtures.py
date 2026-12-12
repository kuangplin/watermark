"""Serialize test deliveries independently of production decoding and expected results."""

import csv
import hashlib
import json
import sqlite3
from contextlib import closing

from pipelines.common.source_formats import DELIMITERS


def quoted(name):
    """Quote a column or table name for SQLite fixtures and DuckDB verification queries."""
    return '"' + name.replace('"', '""') + '"'


def write_source(path, source, columns, rows):
    """Encode fixture rows using the source format in the contract."""
    kind = source["kind"]
    if kind in DELIMITERS:
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter=DELIMITERS[kind])
            writer.writerow(columns)
            writer.writerows(rows)
    elif kind == "sqlite":
        names = ", ".join(map(quoted, columns))
        slots = ", ".join("?" for _ in columns)
        table = quoted(source["table"])
        with closing(sqlite3.connect(path)) as con, con:
            con.execute(f"CREATE TABLE {table} ({names})")
            con.executemany(f"INSERT INTO {table} VALUES ({slots})", rows)
    elif kind in ("pubsub", "pipeline"):
        with path.open("w", encoding="utf-8") as stream:
            for row in rows:
                # A repeated logical message retains its ID across re-ordered captures.
                identity = hashlib.sha256(json.dumps(row).encode()).hexdigest()
                envelope = {"message_id": identity, "data": dict(zip(columns, row))}
                stream.write(json.dumps(envelope) + "\n")
    else:
        raise ValueError(f"Unsupported verification source {kind}")


def fixture_file(stem, source, columns, rows):
    """Give each trial input the file extension expected by its reader."""
    kind = source["kind"]
    suffix = "ndjson" if kind in ("pubsub", "pipeline") else kind
    path = stem.with_name(stem.name + "." + suffix)
    write_source(path, source, columns, rows)
    return path
