"""Prove a scheduled equipment delivery across three independent Airflow DAGs and DuckDB."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import typing
from pathlib import Path
from urllib.request import HTTPCookieProcessor, build_opener

from adapters.duckdb_analytics import connect
from pipelines.common.airflow_state import wait_for_scheduled
from pipelines.common.release import STAGES, bound_release, product_paths, product_token


def verify() -> dict[str, typing.Any]:
    """Follow a scheduler-created raw run to its exact triggered runs and committed output."""
    home = Path(os.environ["AIRFLOW_HOME"])
    data = Path(os.environ["WATERMARK_DATA"])
    raw = wait_for_scheduled(home, dag="equipment_raw")
    _, release_id, _ = bound_release(data, raw["dag_id"], raw["run_id"], 1, bind=False)
    token = product_token(raw["dag_id"], raw["run_id"], release_id)
    downstream = "watermark__" + token["delivery"]
    runs = [raw] + [wait_for_scheduled(home, dag=f"equipment_{stage}", run_id=downstream) for stage in STAGES[1:]]

    if any(run["run_type"] != "operator_triggered" for run in runs[1:]):
        raise ValueError("Expected stage runs triggered by their upstream product DAGs")

    browser = build_opener(HTTPCookieProcessor())
    local_api = "http://127.0.0.1:8080"
    with browser.open(local_api + "/auth/token/login", timeout=10):
        pass
    for run in runs:
        with browser.open(local_api + "/api/v2/dags/" + run["dag_id"], timeout=10) as response:
            if json.load(response).get("dag_id") != run["dag_id"]:
                raise ValueError(f"Airflow session could not read {run['dag_id']}")

    _, database = product_paths(data)
    with connect(database, read_only=True) as con:
        receipts = con.execute(
            """SELECT s.stage, s.result FROM watermark_state.deliveries d
            JOIN watermark_state.stages s USING(run_id, product) WHERE d.product='equipment'
            AND d.delivery=? AND d.release_id=?""",
            [token["delivery"], release_id],
        ).fetchall()
        results = {stage: json.loads(receipt) for stage, receipt in receipts}
        if set(results) != set(STAGES) or any(
            r["release_id"] != release_id or r["delivery"] != token["delivery"] for r in results.values()
        ):
            raise ValueError("Incomplete warehouse receipts for the selected product delivery")
        run_id = results["refined"]["run"]
        marker = con.execute(
            "SELECT pipeline_id,row_count FROM pipeline_publications WHERE run_id=?", [run_id]
        ).fetchone()
        values = con.execute("SELECT site,reading_count,peak_temp FROM refined_equipment ORDER BY site").fetchall()
    with sqlite3.connect(Path(str(database) + ".runs.sqlite").as_uri() + "?mode=ro", uri=True) as trace:
        events = trace.execute("SELECT facts FROM events WHERE run=? AND event='finished'", (run_id,)).fetchall()
    if not any(json.loads(facts).get("publication") == "committed" for (facts,) in events):
        raise ValueError("Matching delivery has no committed terminal event")
    if marker != ("equipment", 2) or values != [("north", 2, 12), ("south", 1, -1)]:
        raise ValueError(f"Unexpected scheduled publication: {marker}, {values}")
    return dict(
        dags={r["dag_id"]: r["run_id"] for r in runs},
        release_id=release_id,
        delivery=token["delivery"],
        warehouse_run=run_id,
        publication="committed",
        rows=values,
    )


if __name__ == "__main__":
    try:
        print(json.dumps(verify(), indent=2))
    except Exception as exc:
        sys.exit(str(exc))
