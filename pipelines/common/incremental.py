"""Pull one bounded SQLite outbox interval and advance only past a checked raw commit."""

from __future__ import annotations

import fcntl
import hashlib
import json
import sqlite3
import typing
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.duckdb_analytics import connect, quote
from adapters.sqlite_snapshot import capture
from pipelines.common.product_runtime import run_stage


def _now() -> str:
    """Return the current UTC timestamp for capture evidence."""
    return datetime.now(timezone.utc).isoformat()


def _ledger(database: Path) -> sqlite3.Connection:
    """Open the warehouse's incremental capture ledger."""
    db = sqlite3.connect(str(database) + ".incremental.sqlite", timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS pulls (
            product TEXT, delivery TEXT, release_id TEXT, source TEXT,
            info TEXT NOT NULL, payload BLOB NOT NULL, acknowledged INTEGER DEFAULT 0,
            PRIMARY KEY(product,delivery));
        CREATE TABLE IF NOT EXISTS health (product TEXT PRIMARY KEY, info TEXT NOT NULL);
    """)
    return db


def incremental_status(database: Path, product: str) -> dict[str, typing.Any]:
    """Last observed poll health and last acknowledged source cursor."""
    ledger = Path(str(database) + ".incremental.sqlite")
    if not ledger.exists():
        return {"status": "never_polled", "checkpoint": None}
    with closing(sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT info FROM health WHERE product=?", (product,)).fetchone()
        return json.loads(row[0]) if row else {"status": "never_polled", "checkpoint": None}


def _health(db: sqlite3.Connection, product: str, info: dict[str, typing.Any]) -> None:
    """Persist the latest capture-health observations for one product."""
    db.execute("INSERT OR REPLACE INTO health VALUES (?,?)", (product, json.dumps(info)))


def _acknowledge(db: sqlite3.Connection, product: str, delivery: str, info: dict[str, typing.Any]) -> None:
    """Advance the consumed interval and persist its capture evidence."""
    with db:
        db.execute("UPDATE pulls SET acknowledged=1 WHERE product=? AND delivery=?", (product, delivery))
        _health(
            db,
            product,
            dict(info, checkpoint=info["high"], delivery=delivery, last_successful_poll=info["observed_at"]),
        )


def _raw_committed(database: Path, product: str, delivery: str, release_id: str, digest: str) -> bool:
    """Check the warehouse for the committed raw delivery."""
    if not database.exists():
        return False
    with connect(database, read_only=True) as con:
        stages = con.execute("""SELECT count(*) FROM information_schema.tables
            WHERE table_schema='watermark_state' AND table_name='stages'""").fetchone()
        if not stages or not stages[0]:
            return False
        return bool(
            con.execute(
                """SELECT 1 FROM watermark_state.deliveries d
            JOIN watermark_state.stages s USING(run_id)
            WHERE d.product=? AND d.delivery=? AND d.release_id=? AND s.stage='raw' AND sha256(d.payload)=?""",
                [product, delivery, release_id, digest],
            ).fetchone()
        )


def _freeze(
    source: Path, contract: dict[str, typing.Any], spec: dict[str, typing.Any], low: int | None, batch_path: Path
) -> dict[str, typing.Any]:
    """Capture the next eligible interval from the source change table."""
    changes = quote(spec.get("change_table", contract["source"]["table"]))
    current = quote(spec.get("current_table", "return_lines"))
    state = quote(spec.get("state_table", "return_feed_state"))
    cursor = "src." + quote(spec.get("cursor", "change_id"))
    committed = "src." + quote(spec.get("captured_at", "captured_at"))
    limit = spec.get("batch_size")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("batch_size must be a positive integer")
    columns = ", ".join(quote(c) for c in contract["columns"])
    source_columns = ", ".join("src." + quote(c) for c in contract["columns"])
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("PRAGMA trusted_schema=OFF")
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        floors = reader.execute(f"SELECT retention_floor FROM {state} WHERE singleton=1").fetchall()
        if len(floors) != 1 or type(floors[0][0]) is not int or floors[0][0] < 0:
            raise ValueError("Invalid retention floor")
        floor = floors[0][0]
        start = low if low is not None else 0
        if low is not None and low < floor:
            raise ValueError(f"Checkpoint {low} fell behind retention floor {floor}; rebootstrap required")
        observed = max(floor, reader.execute(f"SELECT coalesce(max({cursor}),0) FROM {changes} AS src").fetchone()[0])
        if observed < start:
            raise ValueError("Source cursor moved backwards")
        bootstrap = low is None and floor > 0
        high = (
            observed
            if bootstrap or limit is None
            else reader.execute(
                f"SELECT coalesce(max(id),?) FROM (SELECT {cursor} AS id FROM {changes} AS src WHERE {cursor}>? "
                f"ORDER BY {cursor} LIMIT ?)",
                (start, start, limit),
            ).fetchone()[0]
        )
        rows = (
            reader.execute(f"SELECT {source_columns} FROM {current} AS src")
            if bootstrap
            else reader.execute(
                f"SELECT {source_columns} FROM {changes} AS src WHERE {cursor}>? AND {cursor}<=? ORDER BY {cursor}",
                (start, high),
            )
        )
        table = quote(contract["source"]["table"])
        with closing(sqlite3.connect(batch_path)) as batch, batch:
            batch.execute(f"CREATE TABLE {table} ({columns})")
            values = ",".join("?" for _ in contract["columns"])
            count = batch.executemany(f"INSERT INTO {table} VALUES ({values})", rows).rowcount
        backlog_sql = (
            f"SELECT count(*), max(0,(julianday('now')-julianday(min({committed})))*86400) "
            f"FROM {changes} AS src WHERE {cursor}>?"
        )
        backlog_before, age_before = reader.execute(backlog_sql, (start,)).fetchone()
        backlog, age = reader.execute(backlog_sql, (high,)).fetchone()
    digest = hashlib.sha256(capture(batch_path, contract["source"]["table"])).hexdigest()
    return dict(
        payload_sha256=digest,
        low=start,
        high=high,
        observed_high=observed,
        retention_floor=floor,
        mode="bootstrap" if bootstrap else "incremental",
        rows=count,
        backlog=backlog,
        oldest_pending_seconds=age,
        backlog_before=backlog_before,
        oldest_pending_before_seconds=age_before,
        observed_at=_now(),
        status="captured" if count else "empty",
    )


def run_incremental_raw(
    workspace: Path,
    contract: dict[str, typing.Any],
    database: Path,
    delivery: str,
    release_id: str,
    source: typing.Any,
    *,
    airflow: dict[str, typing.Any] | None = None,
    feed: typing.Any = None,
) -> dict[str, typing.Any]:
    """Serialize overlapping pulls. One unresolved raw binding reserves the next interval."""
    product = contract["id"]
    database, source = Path(database).resolve(), Path(source).resolve()
    with open(str(database) + ".incremental.lock", "a+b") as lock, TemporaryDirectory() as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with closing(_ledger(database)) as db:
            last = db.execute(
                "SELECT delivery,release_id,source,info FROM pulls WHERE product=? AND acknowledged=1 ORDER BY rowid DESC LIMIT 1",
                (product,),
            ).fetchone()
            low = json.loads(last["info"])["high"] if last else None
            if last and not _raw_committed(
                database, product, last["delivery"], last["release_id"], json.loads(last["info"])["payload_sha256"]
            ):
                raise ValueError("Checkpoint has no matching raw receipt in target warehouse")
            pending = db.execute(
                "SELECT delivery,release_id,source,info FROM pulls WHERE product=? AND acknowledged=0", (product,)
            ).fetchone()
            if pending and pending["delivery"] != delivery:
                if not _raw_committed(
                    database,
                    product,
                    pending["delivery"],
                    pending["release_id"],
                    json.loads(pending["info"])["payload_sha256"],
                ):
                    raise ValueError(f"Retry pending raw delivery {pending['delivery']} first")
                info = json.loads(pending["info"])
                _acknowledge(db, product, pending["delivery"], info)
                last, low = pending, info["high"]
            binding = db.execute("SELECT * FROM pulls WHERE product=? AND delivery=?", (product, delivery)).fetchone()
            path = Path(temp) / "batch.sqlite"
            if binding:
                if binding["release_id"] != release_id:
                    raise ValueError("Incremental delivery already belongs to a different release")
                info = json.loads(binding["info"])
                path.write_bytes(binding["payload"])
            else:
                if last and str(source) != last["source"]:
                    raise ValueError("Incremental source path differs from checkpoint")
                try:
                    info = _freeze(source, contract, feed or {}, low, path)
                except (sqlite3.Error, ValueError, OSError) as exc:
                    with db:
                        _health(
                            db,
                            product,
                            dict(
                                status="source_error",
                                checkpoint=low,
                                error=str(exc),
                                observed_at=_now(),
                                last_successful_poll=(json.loads(last["info"])["observed_at"] if last else None),
                            ),
                        )
                    raise
                with db:
                    db.execute(
                        "INSERT INTO pulls(product,delivery,release_id,source,info,payload) VALUES (?,?,?,?,?,?)",
                        (product, delivery, release_id, str(source), json.dumps(info), path.read_bytes()),
                    )
                    _health(db, product, dict(info, checkpoint=low, status="pending_raw", delivery=delivery))
            result = run_stage(workspace, contract, database, "raw", delivery, release_id, path, airflow=airflow)
            if not binding or not binding["acknowledged"]:
                if not _raw_committed(database, product, delivery, release_id, info["payload_sha256"]):
                    raise ValueError("Frozen input differs from raw receipt in target warehouse")
                _acknowledge(db, product, delivery, info)
            return dict(result, incremental=dict(info, checkpoint=info["high"]))
