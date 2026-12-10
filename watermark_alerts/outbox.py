"""Persist event identities and independently leased destination deliveries."""

from __future__ import annotations

import json
import sqlite3
import time
import typing
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .ports import AlertPort


@contextmanager
def connection(data: Path) -> Iterator[sqlite3.Connection]:
    """Open the local database and close the handle after each transaction."""
    data.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(data / "alerts.sqlite3", timeout=30)
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(db: sqlite3.Connection) -> None:
    """Create storage for immutable events, per-route state and the local sink."""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events(event_key TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS deliveries(
            event_key TEXT, route TEXT, due REAL DEFAULT 0, token TEXT, attempts INTEGER DEFAULT 0,
            delivered REAL, error TEXT, PRIMARY KEY(event_key,route));
        CREATE TABLE IF NOT EXISTS journal(event_key TEXT PRIMARY KEY,payload TEXT NOT NULL);
    """)


def enqueue(data: Path, key: str, payload: typing.Mapping[str, typing.Any], routes: typing.Iterable[str]) -> None:
    """Freeze the destination list together with the first observed event."""
    with connection(data) as db:
        initialize(db)
        added = db.execute(
            "INSERT OR IGNORE INTO events VALUES (?,?)", (key, json.dumps(payload, allow_nan=False))
        ).rowcount
        if added:
            db.executemany("INSERT INTO deliveries(event_key,route) VALUES (?,?)", [(key, route) for route in routes])


def claim(data: Path) -> tuple[str, str, dict[str, typing.Any], int, str] | None:
    """Lease a single due delivery so unrelated dispatchers can progress."""
    with connection(data) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """
            SELECT event_key,route,payload,attempts FROM deliveries JOIN events USING(event_key)
            WHERE delivered IS NULL AND due<=? ORDER BY due,deliveries.rowid LIMIT 1
        """,
            (time.time(),),
        ).fetchone()
        if row is None:
            return None
        key, route, payload, attempts = row
        token = uuid.uuid4().hex
        db.execute(
            "UPDATE deliveries SET token=?,due=?,attempts=attempts+1 WHERE event_key=? AND route=?",
            (token, time.time() + 300, key, route),
        )
        return key, route, json.loads(payload), attempts, token


def deliver(data: Path, destinations: dict[str, AlertPort]) -> dict[str, int]:
    """Process due work with bounded exponential backoff and secret-free errors."""
    with connection(data) as db:
        initialize(db)
    counts = {"delivered": 0, "failed": 0}
    error: str | None
    while work := claim(data):
        key, route, payload, attempts, token = work
        try:
            destinations[route](key, payload)
        except Exception as exc:
            error = type(exc).__name__
            delivered = None
        else:
            error = None
            delivered = time.time()
        with connection(data) as db:
            changed = db.execute(
                """
                UPDATE deliveries SET delivered=?,due=?,error=?,token=NULL
                WHERE event_key=? AND route=? AND token=?
            """,
                (
                    delivered,
                    time.time() + min(3600, 5 * 2 ** min(attempts, 10)),
                    error,
                    key,
                    route,
                    token,
                ),
            ).rowcount
        counts["failed" if error else "delivered"] += changed
    return counts
