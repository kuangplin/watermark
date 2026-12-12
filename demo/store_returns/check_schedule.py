"""Trace an hourly store returns poll through Airflow and its warehouse publication."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from adapters.duckdb_analytics import connect
from demo.store_returns.report import read_report
from pipelines.common.airflow_state import wait_for_scheduled
from pipelines.common.release import STAGES, bound_release, product_paths, product_token


def verify(home, data):
    """Follow the scheduled returns delivery through its published report."""
    raw = wait_for_scheduled(home, dag="store_returns_raw")
    manifest, release, _ = bound_release(data, raw["dag_id"], raw["run_id"], 1, bind=False)
    if manifest.get("input_mode") != "sqlite_outbox":
        raise ValueError("Scheduled release does not capture a live outbox")
    token = product_token(raw["dag_id"], raw["run_id"], release)
    downstream = "watermark__" + token["delivery"]
    runs = [raw]
    for stage in STAGES[1:]:
        run = wait_for_scheduled(home, dag="store_returns_" + stage, run_id=downstream)
        if run["run_type"] != "operator_triggered":
            raise ValueError(f"Unexpected trigger for {stage}")
        runs.append(run)

    _, database = product_paths(data)
    with connect(database, read_only=True) as con:
        stages = con.execute(
            """SELECT s.stage, s.result FROM watermark_state.deliveries d
            JOIN watermark_state.stages s USING(run_id, product) WHERE d.product='store_returns'
            AND d.delivery=? AND d.release_id=?""",
            [token["delivery"], release],
        ).fetchall()
        results = {stage: json.loads(result) for stage, result in stages}
        if set(results) != set(STAGES) or any(
            receipt["delivery"] != token["delivery"] or receipt["release_id"] != release for receipt in results.values()
        ):
            raise ValueError("Incomplete store returns warehouse receipts")
        marker = con.execute(
            """SELECT row_count FROM pipeline_publications
            WHERE pipeline_id='store_returns' AND run_id=?""",
            [results["refined"]["run"]],
        ).fetchone()
        if marker is None:
            raise ValueError("Missing publication marker for scheduled delivery")
        rows = con.execute("SELECT * FROM refined_store_returns ORDER BY 1, 2").fetchall()
    ledger = Path(str(database) + ".incremental.sqlite")
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as con:
        poll = con.execute(
            """SELECT info FROM pulls WHERE product='store_returns' AND delivery=?
            AND release_id=? AND acknowledged=1""",
            [token["delivery"], release],
        ).fetchone()
        if poll is None:
            raise ValueError("Missing acknowledged poll for the scheduled delivery")
        batch = json.loads(poll[0])
        if batch["rows"] != results["raw"]["delivery_rows"]:
            raise ValueError("Frozen source batch differs from raw delivery count")
    if "expected_report_sha256" in batch and batch["expected_report_sha256"]:
        observed = read_report(data, expected_run=results["refined"]["run"])
        if observed["checkpoint"] != batch["high"] or observed["rows"] != [list(row) for row in rows]:
            raise ValueError("The confirmed report differs from the scheduled source range")
    else:
        observed = None
    return dict(
        confirmed_report=observed,
        dags={run["dag_id"]: run["run_id"] for run in runs},
        **token,
        batch=batch,
        published_rows=marker[0],
        current_report=rows,
    )


if __name__ == "__main__":
    print(json.dumps(verify(Path(os.environ["AIRFLOW_HOME"]), Path(os.environ["WATERMARK_DATA"])), indent=2))
