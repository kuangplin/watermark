"""Local pipeline telemetry, independent of Codex and of the data transaction."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
import typing
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def journal_for(database: str | Path) -> Path:
    """Locate the delivery journal associated with a warehouse."""
    configured = os.environ.get("PIPE_TRACE_DB")
    return Path(configured) if configured else Path(str(database) + ".runs.sqlite")


class DeliveryTrace:
    """Append ordered evidence for the stages of one delivery."""

    def __init__(
        self,
        database: Path,
        source: typing.Any,
        pipeline: typing.Any = None,
        *,
        run_id: typing.Any = None,
        stage: str = "intake",
        context: dict[str, typing.Any] | None = None,
    ) -> None:
        """Bind run identity and execution context to the journal."""
        self.id = run_id or str(uuid4())
        self.database = Path(database).resolve()
        self.path = journal_for(self.database)
        self.unavailable = False
        self.stage = stage
        self.context = context or {}
        self.mark(
            "started",
            source=source.name,
            database=self.database.name,
            pipeline=pipeline,
            job=os.environ.get("PIPE_TRACE_JOB"),
            attempt=os.environ.get("PIPE_TRACE_ATTEMPT"),
        )

    def mark(self, event: str, **facts: object) -> None:
        """Append an event with its stage, timing and measured facts."""
        if self.unavailable:
            return
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        try:
            db = sqlite3.connect(self.path, timeout=3)
            try:
                with db:
                    db.execute("""CREATE TABLE IF NOT EXISTS events (
                        seq INTEGER PRIMARY KEY, run TEXT, at TEXT, stage TEXT,
                        event TEXT, facts TEXT)""")
                    db.execute("CREATE INDEX IF NOT EXISTS events_run ON events(run,seq)")
                    if event == "started" and self.context.get("airflow"):
                        db.execute("""CREATE INDEX IF NOT EXISTS events_airflow ON events(
                            json_extract(facts,'$.airflow.dag_id'),json_extract(facts,'$.airflow.run_id'))
                            WHERE event='started'""")
                    db.execute(
                        "INSERT INTO events(run,at,stage,event,facts) VALUES (?,?,?,?,?)",
                        (self.id, now, self.stage, event, json.dumps({**self.context, **facts})),
                    )
            finally:
                db.close()
        except sqlite3.Error as exc:
            self.unavailable = True
            print(f"Pipeline trace unavailable for {self.id}: {type(exc).__name__}", file=sys.stderr)

    @contextmanager
    def operation(self, name: str) -> Iterator[dict[str, object]]:
        """Record work within the stage without changing its attempt identity."""
        started = time.monotonic()
        self.mark("operation_started", operation=name)
        facts: dict[str, object] = {}
        state = "interrupted"
        try:
            yield facts
        except Exception as exc:
            facts.update(getattr(exc, "diagnostic", {}), error_type=type(exc).__name__)
            state = "failed"
            raise
        else:
            state = "completed"
        finally:
            duration = round((time.monotonic() - started) * 1000, 2)
            self.mark("operation_" + state, operation=name, duration_ms=duration, **facts)
            if self.context.get("airflow"):
                print(
                    json.dumps(
                        dict(
                            stage=self.stage,
                            operation=name,
                            status=state,
                            duration_ms=duration,
                            **facts,
                        )
                    ),
                    file=sys.stderr,
                    flush=True,
                )

    @contextmanager
    def step(self, stage: str) -> Iterator[dict[str, object]]:
        """Update the active stage and record its transition."""
        self.stage = stage
        start = time.monotonic()
        self.mark("stage_started")
        facts: dict[str, object] = {}
        try:
            yield facts
        except Exception as exc:
            # Only controlled diagnostics enter the journal; never serialize input rows.
            diagnostic = getattr(exc, "diagnostic", {})
            self.mark(
                "stage_failed",
                error_type=type(exc).__name__,
                **diagnostic,
                duration_ms=round((time.monotonic() - start) * 1000, 2),
                **facts,
            )
            raise
        else:
            self.mark(
                "stage_completed",
                duration_ms=round((time.monotonic() - start) * 1000, 2),
                **facts,
            )


def fingerprint(queries: object) -> str:
    """Hash query definitions using a deterministic JSON encoding."""
    return hashlib.sha256(json.dumps(queries, sort_keys=True).encode()).hexdigest()


def read_events(
    path: Path, run: str | None = None, limit: int = 20, pipeline: str | None = None
) -> list[dict[str, typing.Any]]:
    """Load recorded delivery events from the selected journal."""
    if not path.is_file():
        return []
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        predicates, params = [], []
        if pipeline is not None:
            predicates.append(
                "run IN (SELECT run FROM events WHERE event='started' AND json_extract(facts,'$.pipeline')=?)"
            )
            params.append(pipeline)
        if run:
            predicates.append("run=?")
            params.append(run)
        where = " WHERE " + " AND ".join(predicates) if predicates else ""
        rows = db.execute(
            "SELECT run,at,stage,event,facts FROM events WHERE run IN ("
            "SELECT run FROM events" + where + " GROUP BY run ORDER BY max(seq) DESC LIMIT ?)"
            " ORDER BY seq",
            [*params, limit],
        )
        return [dict(run=r, at=t, stage=s, event=e, **json.loads(f)) for r, t, s, e, f in rows]
    finally:
        db.close()


def summaries(events: typing.Iterable[dict[str, typing.Any]]) -> list[dict[str, typing.Any]]:
    """Group journal events into per-run status summaries."""
    runs = {}
    for item in events:
        key = item["run"]
        if key not in runs:
            runs[key] = {
                "run": key,
                "source": item.get("source"),
                "started": item["at"],
                "pipeline": item.get("pipeline"),
                "publication": "unconfirmed",
            }
        summary = runs[key]
        summary.update(last_event=item["event"], last_stage=item["stage"], updated=item["at"])
        if "upstream" in item:
            summary["upstream"] = item["upstream"]
        if "publication" in item:
            summary["publication"] = item["publication"]
        if item["event"] == "stage_failed":
            summary.setdefault("first_failure", item)
    return sorted(runs.values(), key=lambda r: r["updated"], reverse=True)
