"""Persist first scheduled stage completion times independently of deadline reconciliation."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from pipelines.common.product_layout import STAGES

DB = "sla-monitor.sqlite"
UTC = timezone.utc
COMMIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS commits (
    product TEXT NOT NULL, interval_end TEXT NOT NULL, scope TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY (product, interval_end, scope));
"""


def instant(value):
    """Normalize both scheduler interval strings and clock readings to aware UTC."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A scheduled interval must carry a timezone")
    return value.astimezone(UTC)


def mark_complete(data, name, interval_end, stage, *, now=None):
    """Preserve the first observed completion, including commits preceding enrollment."""
    if stage not in STAGES:
        raise ValueError(f"Unexpected scheduled stage {stage}")
    data.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(data / DB, timeout=30)) as con, con:
        con.execute(COMMIT_SCHEMA)
        con.execute(
            "INSERT OR IGNORE INTO commits VALUES (?,?,?,?)",
            (
                name,
                instant(interval_end).isoformat(),
                stage,
                instant(now or datetime.now(UTC)).isoformat(),
            ),
        )
