"""Reconcile scheduled delivery deadlines independently of Airflow task execution."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import typing
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Thread
from zoneinfo import ZoneInfo

from croniter import croniter

from harness.metadata import parse_yaml
from pipelines.common.completion import COMMIT_SCHEMA, DB, instant
from pipelines.common.product_layout import STAGES
from pipelines.common.release import current_releases

UTC = timezone.utc
SCHEMA = """
CREATE TABLE IF NOT EXISTS cursors (product TEXT PRIMARY KEY, boundary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS expectations (
    product TEXT NOT NULL, interval_end TEXT NOT NULL, scope TEXT NOT NULL, deadline TEXT NOT NULL,
    watch TEXT, state TEXT NOT NULL DEFAULT 'pending', completed_at TEXT, detail TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (product, interval_end, scope));
CREATE INDEX IF NOT EXISTS sla_history ON expectations(interval_end, product, scope);
CREATE INDEX IF NOT EXISTS sla_incidents ON expectations(interval_end, product, scope)
    WHERE state IN ('late','failed');
CREATE INDEX IF NOT EXISTS sla_state_history ON expectations(state, interval_end, product, scope);
CREATE INDEX IF NOT EXISTS sla_scope_history ON expectations(scope, interval_end, product);
CREATE TABLE IF NOT EXISTS notifications (key TEXT PRIMARY KEY, payload TEXT NOT NULL);
"""


def connect(data: Path) -> sqlite3.Connection:
    """Create a durable ledger shared by the watcher and committing workers."""
    data.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(data / DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript(COMMIT_SCHEMA + SCHEMA)
    return con


def boundary(schedule: dict[str, typing.Any], base: datetime, forward: bool) -> datetime:
    """Apply Airflow cron interval wall-clock and repeated-hour conventions."""
    zone = ZoneInfo(schedule["timezone"])
    local = base.astimezone(zone)
    naive = local.replace(tzinfo=None)
    cron = croniter(schedule["cron"], naive)
    target = cron.get_next(datetime) if forward else cron.get_prev(datetime)
    if cron.expanded[1] == ["*"]:
        return base + (target - naive)
    # Pendulum selects the later instant on a fold and moves a nonexistent wall time forward.
    first = target.replace(tzinfo=zone, fold=0).astimezone(UTC)
    second = target.replace(tzinfo=zone, fold=1).astimezone(UTC)
    return max(first, second)


def enroll(con: typing.Any, manifest: typing.Mapping[str, typing.Any], now: datetime) -> None:
    """Pin policies to elapsed intervals and atomically advance the enrollment cursor."""
    if manifest["version"] != 4:
        return
    name, files = manifest["pipeline"], manifest["files"]
    contract = parse_yaml(files[f"contracts/{name}/contract.yaml"])
    layers = {s: parse_yaml(files[f"pipelines/{s}/{name}/layer.yaml"]) for s in STAGES}
    rules = {s: meta["sla"] for s, meta in {"product": contract, **layers}.items() if "sla" in meta}
    if "file_watch" in layers["raw"]:
        rules["file"] = layers["raw"]["file_watch"]
    if not rules:
        con.execute("DELETE FROM cursors WHERE product=?", (name,))
        return
    schedule = layers["raw"]["schedule"]
    last = con.execute("SELECT boundary FROM cursors WHERE product=?", (name,)).fetchone()
    if last:
        end = boundary(schedule, instant(last[0]), True)
    else:
        end = boundary(schedule, now + timedelta(microseconds=1), False)
        if end > now:
            end = boundary(schedule, end - timedelta(hours=2), False)
    # Bound each transaction while retaining the remaining backlog for future polls.
    for _ in range(256):
        if end > now:
            break
        for scope, policy in rules.items():
            deadline = end + timedelta(seconds=policy["deadline_seconds"])
            con.execute(
                "INSERT OR IGNORE INTO expectations(product,interval_end,scope,deadline,watch) VALUES (?,?,?,?,?)",
                (
                    name,
                    end.isoformat(),
                    scope,
                    deadline.isoformat(),
                    json.dumps(policy) if scope == "file" else None,
                ),
            )
        con.execute("INSERT OR REPLACE INTO cursors VALUES (?,?)", (name, end.isoformat()))
        following = boundary(schedule, end, True)
        if following <= end:
            raise ValueError(f"Schedule failed to advance for {name}")
        end = following


def transition(
    con: typing.Any, row: dict[str, typing.Any], state: str, completed: typing.Any, detail: typing.Any
) -> None:
    """Persist a deadline outcome and its notification intent in the same transaction."""
    key = (row["product"], row["interval_end"], row["scope"])
    con.execute(
        "UPDATE expectations SET state=?, completed_at=?, detail=? WHERE product=? AND interval_end=? AND scope=?",
        (state, completed, detail, *key),
    )
    if row["state"] != state and state in {"late", "failed", "recovered"}:
        event = {k: row[k] for k in ("product", "interval_end", "scope", "deadline")}
        event.update(state=state, completed_at=completed, detail=detail)
        con.execute(
            "INSERT OR IGNORE INTO notifications VALUES (?,?)",
            ("sla/" + "/".join((*key, state)), json.dumps(event)),
        )


def reconcile(con: typing.Any, data: Path, row: dict[str, typing.Any], now: datetime, observe: typing.Any) -> None:
    """Compare first commit or arrival against the immutable deadline of this interval."""
    scope, name, end = row["scope"], row["product"], row["interval_end"]
    watch = json.loads(row["watch"]) if row["watch"] else None
    detail = "Waiting for scheduled file"
    completed = None
    if watch:
        try:
            arrival = observe(data, name, instant(end), watch, now=now)
            completed = instant(arrival).isoformat() if arrival else None
        except OSError as exc:
            detail = f"Input storage inaccessible: {exc}"
    else:
        stage = "refined" if scope == "product" else scope
        commits = dict(
            con.execute(
                "SELECT scope,at FROM commits WHERE product=? AND interval_end=?",
                (name, end),
            )
        )
        completed = commits.get(stage)
        previous = {"raw": None, "trusted": "raw", "refined": "trusted"}[stage]
        detail = f"Waiting for {stage} commit"
        if previous and previous in commits:
            detail += f" after {previous} committed"
    deadline = instant(row["deadline"])
    if completed and instant(completed) <= deadline:
        if row["state"] == "late":
            transition(
                con,
                row,
                "recovered",
                completed,
                "On-time completion confirmed after alert",
            )
        else:
            transition(con, row, "on_time", completed, "Deadline met")
        return
    if not completed and now < deadline:
        transition(con, row, "pending", None, detail)
        return
    if watch and watch.get("on_late", "wait") == "fail" and not detail.startswith("Input storage inaccessible"):
        transition(con, row, "failed", completed, "Scheduled file missed hard cutoff")
        return
    if row["state"] != "late" or row["detail"] != detail:
        transition(con, row, "late", None, detail)
    if completed:
        transition(con, row, "recovered", completed, "Completed after deadline")


@contextmanager
def isolate_policy(con: typing.Any, label: str | tuple[str, str, str]) -> typing.Iterator[None]:
    """Roll back an invalid historical policy while allowing valid neighbors to proceed."""
    con.execute("SAVEPOINT deadline_policy")
    try:
        yield
    except (ValueError, LookupError, TypeError, OverflowError, AttributeError) as exc:
        con.execute("ROLLBACK TO deadline_policy")
        logging.error("Invalid deadline metadata for %s: %s", label, exc)
    finally:
        con.execute("RELEASE deadline_policy")


def tick(
    data: Path,
    now: datetime | None = None,
    active: typing.Mapping[str, typing.Mapping[str, typing.Any]] | None = None,
    *,
    publish: typing.Any = None,
    observe: typing.Any = None,
) -> None:
    """Enroll elapsed intervals, evaluate outstanding deadlines, and relay durable intents."""
    now = instant(now or datetime.now(UTC))
    if active is None:
        active = current_releases(
            data,
            on_invalid=lambda dag, exc: logging.error("Invalid active release %s: %s", dag, exc),
        )
    if publish is None:
        from watermark_alerts import publish
    if observe is None:
        from pipelines.common.file_watch import arrival_time as observe
    with closing(connect(data)) as con:
        with con:
            con.execute("BEGIN IMMEDIATE")
            for dag, manifest in active.items():
                with isolate_policy(con, dag):
                    enroll(con, manifest, now)
            rows = con.execute("SELECT * FROM expectations WHERE state IN ('pending','late')").fetchall()
            for row in rows:
                with isolate_policy(con, (row["product"], row["interval_end"], row["scope"])):
                    reconcile(con, data, row, now, observe)
        for entry in con.execute("SELECT key,payload FROM notifications ORDER BY rowid").fetchall():
            try:
                publish(data, entry["key"], json.loads(entry["payload"]))
            except Exception:
                logging.exception("SLA notification remains pending: %s", entry["key"])
                break
            with con:
                con.execute("DELETE FROM notifications WHERE key=?", (entry["key"],))


def status_page(
    data: Path | None, *, product: str = "", state: str = "open", scope: str = "", limit: int = 40, cursor: str = ""
) -> dict[str, typing.Any]:
    """Read one newest-first page, keeping subsequent inserts outside its cursor traversal."""
    if not 1 <= limit <= 200:
        raise ValueError("SLA page size must be between 1 and 200")
    if state not in {
        "recent",
        "open",
        "late",
        "failed",
        "pending",
        "recovered",
        "on_time",
    }:
        raise ValueError("Unknown SLA state")
    if scope and scope not in {*STAGES, "product", "file"}:
        raise ValueError("Unknown SLA scope")
    filters = [product, state, scope]
    conditions = ["rowid <= ?"]
    values = []
    if cursor:
        token = json.loads(cursor)
        if not (
            isinstance(token, list)
            and len(token) == 5
            and token[0] == filters
            and type(token[1]) is int
            and 0 <= token[1] <= 2**63 - 1
            and all(isinstance(key, str) for key in token[2:])
        ):
            raise ValueError("Invalid SLA page cursor for these filters")
        conditions.append("(interval_end, product, scope) < (?, ?, ?)")
        values.extend(token[2:])
    if state == "open":
        conditions.append("state IN ('late','failed')")
    elif state != "recent":
        conditions.append("state = ?")
        values.append(state)
    for column, value in (("product", product), ("scope", scope)):
        if value:
            conditions.append(column + " = ?")
            values.append(value)
    if data is None or not (data / DB).exists():
        return {"rows": [], "next_cursor": None}
    with closing(connect(data)) as con:
        con.execute("BEGIN")
        ceiling = token[1] if cursor else con.execute("SELECT coalesce(max(rowid),0) FROM expectations").fetchone()[0]
        rows = [
            dict(row)
            for row in con.execute(
                "SELECT product, interval_end, scope, deadline, state, completed_at, detail FROM expectations WHERE "
                + " AND ".join(conditions)
                + " ORDER BY interval_end DESC, product DESC, scope DESC LIMIT ?",
                (ceiling, *values, limit + 1),
            )
        ]
    continuation = None
    if len(rows) > limit:
        rows.pop()
        last = rows[-1]
        continuation = json.dumps([filters, ceiling, last["interval_end"], last["product"], last["scope"]])
    return {"rows": rows, "next_cursor": continuation}


def status(data: Path) -> list[dict[str, typing.Any]]:
    """Return the most recent deadline records for existing local callers."""
    return status_page(data, state="recent", limit=200)["rows"]


def dispatch_loop(data: Path) -> None:
    """Retry notifications independently so a slow endpoint cannot delay file observations."""
    from watermark_alerts import dispatch

    while True:
        try:
            dispatch(data)
        except Exception:
            logging.exception("Scheduled notification dispatch will retry")
        time.sleep(5)


def main() -> None:
    """Continuously reconcile schedules and isolate remote dispatch from the polling clock."""
    data = Path(os.environ["WATERMARK_DATA"])
    Thread(target=dispatch_loop, args=(data,), daemon=True).start()
    while True:
        try:
            tick(data)
        except Exception:
            logging.exception("Scheduled deadline reconciliation will retry")
        time.sleep(5)


if __name__ == "__main__":
    main()
