"""Pull one bounded SQLite outbox interval and advance only past a checked raw commit."""

from contextlib import closing
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import duckdb

from adapters.sqlite_snapshot import capture
from adapters.publication import visible_report
from adapters.duckdb_analytics import connect, quote
from pipelines.common.product_runtime import run_stage
from pipelines.common.records import report_digest, typed_row


def _now():
    """Return the current UTC timestamp for capture evidence."""
    return datetime.now(timezone.utc).isoformat()


def _ledger(database):
    """Open the warehouse's incremental capture ledger."""
    db = sqlite3.connect(str(database) + ".incremental.sqlite", timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS pulls (
            product TEXT, delivery TEXT, release_id TEXT, source TEXT,
            info TEXT NOT NULL, payload BLOB NOT NULL, acknowledged INTEGER DEFAULT 0,
            PRIMARY KEY(product,delivery));
        CREATE TABLE IF NOT EXISTS confirmations (
            product TEXT, delivery TEXT, run_id TEXT, release_id TEXT, observed_at TEXT NOT NULL,
            PRIMARY KEY(product,delivery,run_id,release_id));
        CREATE TABLE IF NOT EXISTS health (product TEXT PRIMARY KEY, info TEXT NOT NULL);
    """)
    return db


def confirm_report(database, product, receipt, observed):
    """Keep the first successful read of a delivery, even after a task retry."""
    key = (product, receipt["delivery"], receipt["run"], receipt["release_id"])
    with closing(_ledger(database)) as db, db:
        db.execute("INSERT OR IGNORE INTO confirmations VALUES (?,?,?,?,?)", (*key, observed.isoformat()))
        row = db.execute(
            """SELECT observed_at FROM confirmations
            WHERE product=? AND delivery=? AND run_id=? AND release_id=?""",
            key,
        ).fetchone()
        return datetime.fromisoformat(row[0])


def incremental_status(database, product):
    """Show the last poll, the actual publication and its first successful read separately."""
    ledger = Path(str(database) + ".incremental.sqlite")
    empty = {"status": "never_polled", "checkpoint": None}
    if not ledger.exists():
        return empty
    with closing(sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT info FROM health WHERE product=?", (product,)).fetchone()
        if not row:
            return empty
        info = json.loads(row[0])
        info.update(published_checkpoint=None, confirmed_checkpoint=None, report_status="pending")
        if info["status"] == "source_error":
            info["report_status"] = "source_error"
        if not Path(database).is_file():
            return dict(info, report_status="unavailable")
        try:
            with connect(database, read_only=True) as reader:
                report = visible_report(reader, product)
        except (OSError, ValueError, duckdb.Error):
            return dict(info, report_status="unavailable")
        if not report or "coverage" not in report:
            return info
        coverage = report["coverage"]
        info.update(published_checkpoint=coverage["high"], published_delivery=report["delivery"])
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='confirmations'").fetchone():
            return info
        confirmation = db.execute(
            """SELECT observed_at FROM confirmations
            WHERE product=? AND delivery=? AND run_id=? AND release_id=?""",
            (product, report["delivery"], report["run"], report["release_id"]),
        ).fetchone()
        if confirmation:
            observed = datetime.fromisoformat(confirmation[0])
            elapsed = observed - datetime.fromisoformat(coverage["observed_at"])
            recorded = coverage.get("oldest_change_recorded_at")
            if recorded:
                info["oldest_change_to_read_seconds"] = (observed - datetime.fromisoformat(recorded)).total_seconds()
            info.update(
                confirmed_checkpoint=coverage["high"],
                confirmed_delivery=report["delivery"],
                confirmed_release=report["release_id"],
                confirmed_run=report["run"],
                confirmed_at=confirmation[0],
                capture_to_read_seconds=elapsed.total_seconds(),
            )
            if (
                info["status"] in ("captured", "empty")
                and report["delivery"] == info["delivery"]
                and info["backlog"] == 0
            ):
                info["report_status"] = "confirmed"
        return info


def _health(db, product, info):
    """Persist the latest capture-health observations for one product."""
    db.execute("INSERT OR REPLACE INTO health VALUES (?,?)", (product, json.dumps(info)))


def _acknowledge(db, product, delivery, info):
    """Advance the consumed interval and persist its capture evidence."""
    with db:
        db.execute("UPDATE pulls SET acknowledged=1 WHERE product=? AND delivery=?", (product, delivery))
        _health(
            db,
            product,
            dict(info, checkpoint=info["high"], delivery=delivery, last_successful_poll=info["observed_at"]),
        )


def _raw_committed(database, product, delivery, release_id, digest):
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


def _source_control(reader, control, columns):
    """Fingerprint independent producer totals in the same snapshot as the outbox."""
    fields = ", ".join(map(quote, columns))
    relation = quote(control["relation"])
    partition = list(columns).index(control["partition"])
    missing = set(control["required"])

    def expected():
        """Normalize SQLite values to the contracted output types."""
        for i, row in enumerate(reader.execute(f"SELECT {fields} FROM {relation}"), 1):
            values = typed_row(dict(zip(columns, row)), columns, i, optional=columns)
            missing.discard(values[partition])
            yield values

    digest = report_digest(expected())
    if missing:
        raise ValueError(f"Source control missing {len(missing)} required partition(s)")
    return digest


def _freeze(source, contract, spec, low, batch_path):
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
        control = spec.get("source_control")
        if control and high != observed:
            raise ValueError("Current source totals require a full outbox drain")
        expected = _source_control(reader, control, contract["output"]["columns"]) if control else None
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
        oldest = reader.execute(
            f"SELECT strftime('%Y-%m-%dT%H:%M:%f+00:00',min({committed})) FROM {changes} AS src "
            f"WHERE {cursor}>? AND {cursor}<=?",
            (start, high),
        ).fetchone()[0]
        backlog_sql = (
            f"SELECT count(*), max(0,(julianday('now')-julianday(min({committed})))*86400) "
            f"FROM {changes} AS src WHERE {cursor}>?"
        )
        backlog_before, age_before = reader.execute(backlog_sql, (start,)).fetchone()
        backlog, age = reader.execute(backlog_sql, (high,)).fetchone()
    digest = hashlib.sha256(capture(batch_path, contract["source"]["table"])).hexdigest()
    return dict(
        payload_sha256=digest,
        expected_report_sha256=expected,
        low=start,
        high=high,
        observed_high=observed,
        retention_floor=floor,
        mode="bootstrap" if bootstrap else "incremental",
        rows=count,
        backlog=backlog,
        oldest_pending_seconds=age,
        oldest_change_recorded_at=None if bootstrap else oldest,
        backlog_before=backlog_before,
        oldest_pending_before_seconds=age_before,
        observed_at=_now(),
        status="captured" if count else "empty",
    )


def run_incremental_raw(workspace, contract, database, delivery, release_id, source, *, airflow=None, feed=None):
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
            result = run_stage(
                workspace, contract, database, "raw", delivery, release_id, path, airflow=airflow, coverage=info
            )
            if not binding or not binding["acknowledged"]:
                if not _raw_committed(database, product, delivery, release_id, info["payload_sha256"]):
                    raise ValueError("Frozen input differs from raw receipt in target warehouse")
                _acknowledge(db, product, delivery, info)
            return dict(result, incremental=dict(info, checkpoint=info["high"]))
