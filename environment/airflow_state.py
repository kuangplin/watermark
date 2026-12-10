"""Read scheduler history and follow a specific run in the standalone SQLite deployment."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time


def _runs(home, conditions, parameters, limit):
    """Read delivery and ingest-task status from local metadata, filtering before limiting."""
    db = Path(home) / "airflow.db"
    if not db.is_file():
        return []
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='dag_run'").fetchone():
            return []
        rows = con.execute(f"""SELECT d.dag_id,d.run_id,d.state,d.run_type,d.start_date,d.end_date,
            t.task_id,t.state AS task_state,t.try_number FROM dag_run d
            LEFT JOIN task_instance t ON t.dag_id=d.dag_id AND t.run_id=d.run_id AND t.task_id='ingest'
            WHERE d.dag_id='pipeline_delivery' {conditions} ORDER BY d.id DESC LIMIT ?""",
                           (*parameters, limit))
        return [dict(row) for row in rows]


def recent(home):
    """Return the twenty newest delivery runs for the console history."""
    return _runs(home, "", (), 20)


def wait_for_scheduled(home, timeout=150):
    """Select the latest scheduler-created run once, then follow its ingest task."""
    deadline = time.monotonic() + timeout
    selected = None
    while True:
        condition = "AND d.run_type='scheduled'"
        if selected is None:
            rows = _runs(home, condition, (), 1)
        else:
            rows = _runs(home, condition + " AND d.run_id=?", (selected,), 1)
            if not rows:
                raise ValueError(f"Selected scheduled run disappeared: {selected}")
        if rows:
            run = rows[0]
            selected = run["run_id"]
            if run["state"] == "failed":
                raise ValueError(f"Scheduled DAG failed: {selected}")
            if run["state"] == "success":
                if run["task_state"] != "success":
                    raise ValueError(f"Scheduled DAG {selected} completed with ingest state {run['task_state']}")
                return run
        if time.monotonic() >= deadline:
            target = f"scheduled run {selected}" if selected else "a scheduler-created run"
            raise ValueError(f"Timed out waiting for {target}. Inspect Airflow run history and ./watermark logs.")
        time.sleep(2)
