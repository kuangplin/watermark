"""Read scheduler history and follow exact product DAG runs in standalone Airflow."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time


def _runs(home, conditions, parameters, limit):
    """Return Watermark DAG runs with the matching stage task, filtering before limiting."""
    db = Path(home) / "airflow.db"
    if not db.is_file():
        return []
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='dag_run'").fetchone():
            return []
        rows = con.execute(f"""WITH runs AS (
                SELECT *, CASE
                    WHEN dag_id='pipeline_delivery' THEN 'ingest'
                    WHEN dag_id GLOB '*_raw' THEN 'raw'
                    WHEN dag_id GLOB '*_trusted' THEN 'trusted'
                    WHEN dag_id GLOB '*_refined' THEN 'refined' END AS stage
                FROM dag_run)
            SELECT d.dag_id,d.run_id,d.state,d.run_type,d.start_date,d.end_date,
            t.task_id,t.state AS task_state,t.try_number FROM runs d
            LEFT JOIN task_instance t ON t.rowid=(
                SELECT ti.rowid FROM task_instance ti
                WHERE ti.dag_id=d.dag_id AND ti.run_id=d.run_id AND ti.task_id=d.stage
                ORDER BY ti.try_number DESC, ti.rowid DESC LIMIT 1)
            WHERE d.stage IS NOT NULL {conditions} ORDER BY d.id DESC LIMIT ?""", (*parameters, limit))
        return [dict(row) for row in rows]


def recent(home):
    """Return the twenty newest product and legacy runs for the console history."""
    return _runs(home, "", (), 20)


def wait_for_scheduled(home, timeout=180, *, dag="pipeline_delivery", run_id=None):
    """Follow one scheduled raw run or its deterministic downstream run through completion."""
    deadline = time.monotonic() + timeout
    selected = run_id
    observed = False
    while True:
        condition = "AND d.dag_id=?"
        params = (dag,)
        if run_id is None:
            condition += " AND d.run_type='scheduled'"
        if selected is not None:
            condition += " AND d.run_id=?"
            params += (selected,)
        rows = _runs(home, condition, params, 1)
        if rows:
            observed = True
            run = rows[0]
            selected = run["run_id"]
            if run["state"] == "failed":
                raise ValueError(f"Scheduled DAG failed: {selected} ({dag})")
            if run["state"] == "success":
                if run["task_state"] != "success":
                    raise ValueError(f"Completed DAG {dag}/{selected} has task state {run['task_state']}")
                return run
        elif observed:
            raise ValueError(f"Selected DAG run disappeared: {dag}/{selected}")
        if time.monotonic() >= deadline:
            raise ValueError(f"Timed out waiting for {dag}/{selected or 'scheduled run'}. Inspect Airflow run history.")
        time.sleep(2)
