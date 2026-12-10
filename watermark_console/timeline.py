"""Read delivery traces by exact identity and assemble stage executions in journal order."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

from adapters.duckdb_analytics import connect
from pipelines.common.release import product_token

PRODUCT_STAGES = ("raw", "trusted", "refined")
FAILURE_FACTS = (
    "error_type",
    "rule",
    "expected",
    "actual",
    "measure",
    "field",
    "source_row",
    "expected_rows",
    "actual_rows",
)
RESERVED = {
    "run",
    "stage",
    "event",
    "at",
    "source",
    "database",
    "pipeline",
    "job",
    "attempt",
    "execution_id",
    "airflow",
    "delivery",
    "duration_ms",
    *FAILURE_FACTS,
}


def find_airflow_delivery(journal: Path, database: Path, dag_id: str, dag_run_id: str) -> str | None:
    """Use the recorded DAG/run pair or the original V2 scheduler's deterministic binding."""
    if journal.is_file():
        with closing(sqlite3.connect(journal.resolve().as_uri() + "?mode=ro", uri=True)) as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                hits = con.execute(
                    """SELECT DISTINCT run FROM events WHERE event='started'
                    AND json_extract(facts,'$.airflow.dag_id')=? AND json_extract(facts,'$.airflow.run_id')=?
                    LIMIT 2""",
                    [dag_id, dag_run_id],
                ).fetchall()
                if hits:
                    return hits[0][0] if len(hits) == 1 else None
    # V2 journals before attempt IDs have a deterministic raw token and triggered run IDs.
    name, _, stage = dag_id.rpartition("_")
    if not name or stage not in PRODUCT_STAGES or not database.is_file():
        return None
    if stage == "raw":
        delivery = product_token(dag_id, dag_run_id, "")["delivery"]
    elif re.fullmatch(r"watermark__[a-f0-9]{64}", dag_run_id):
        delivery = dag_run_id[len("watermark__") :]
    else:
        return None
    with connect(database, read_only=True) as con:
        if not con.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema='watermark_state' AND table_name='deliveries'"
        ).fetchone():
            return None
        row = con.execute(
            "SELECT run_id::VARCHAR FROM watermark_state.deliveries WHERE product=? AND delivery=?", [name, delivery]
        ).fetchone()
        return row[0] if row else None


def stage_timeline(events: list[dict[str, Any]], run: str | None) -> list[dict[str, Any]]:
    """Keep modern execution UUIDs intact, including overlapping and incomplete attempts."""
    events = [event for event in events if event["run"] == run]
    if not events:
        return []
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    keyed: dict[tuple[str, str], dict[str, Any]] = {}
    last: dict[str, dict[str, Any]] = {}
    intake = None
    for e in events:
        stage = e["stage"]
        kind = e["event"]
        execution = e.get("execution_id")
        if not execution and kind == "started" and stage == "intake":
            intake = e
            continue
        if stage == "intake":
            continue
        attempt = keyed.get((stage, execution)) if execution else last.get(stage)
        if attempt is None or (not execution and kind == "stage_started"):
            attempt = dict(
                execution_id=execution,
                stage=stage,
                attempt=len(groups[stage]) + 1,
                status="unfinished",
                started=e["at"],
                ended=None,
                duration_ms=None,
                airflow=e.get("airflow"),
                metrics={},
                failure=None,
                events=[],
            )
            groups[stage].append(attempt)
            if execution:
                keyed[stage, execution] = attempt
            last[stage] = attempt
            if intake:
                attempt["events"].append(intake)
                intake = None
        attempt["events"].append(e)
        if e.get("airflow"):
            attempt["airflow"] = e["airflow"]
        if kind in (
            "stage_completed",
            "layer_committed",
            "finished",
            "stage_failed",
            "failed",
        ):
            failed = kind in ("stage_failed", "failed")
            attempt.update(status="failed" if failed else "completed", ended=e["at"])
            if "duration_ms" in e:
                attempt["duration_ms"] = e["duration_ms"]
            if failed:
                evidence = attempt["failure"] or {
                    "rule": None,
                    "expected": None,
                    "actual": None,
                }
                evidence.update({field: e[field] for field in FAILURE_FACTS if field in e})
                if evidence["expected"] is None:
                    evidence["expected"] = evidence.get("expected_rows")
                if evidence["actual"] is None:
                    evidence["actual"] = evidence.get("actual_rows")
                attempt["failure"] = evidence
            attempt["metrics"].update({field: value for field, value in e.items() if field not in RESERVED})
            for field in ("expected_rows", "actual_rows"):
                if field in e:
                    attempt["metrics"][field] = e[field]
    # Preserve stages introduced by other compatible runtimes as well.
    return [
        dict(
            stage=stage,
            status=groups[stage][-1]["status"] if groups[stage] else "pending",
            attempts=groups[stage],
        )
        for stage in dict.fromkeys([*PRODUCT_STAGES, *groups])
    ]
