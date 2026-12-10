"""Check scheduler provenance, task output, DuckDB publication and the delivery journal."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from urllib.request import HTTPCookieProcessor, build_opener

import duckdb
from airflow_state import recent


def verify():
    home = Path(os.environ["AIRFLOW_HOME"])
    data = Path(os.environ["LAB_DATA"])
    deadline = time.monotonic() + 150
    while True:
        run = next((r for r in recent(home) if r["run_type"] == "scheduled"), None)
        if run and run["state"] == "failed":
            raise ValueError(f"Scheduled DAG failed: {run['run_id']}")
        if run and run["state"] == run["task_state"] == "success":
            break
        if time.monotonic() >= deadline:
            raise ValueError("No successful scheduled run yet. Inspect Airflow run history and ./lab logs.")
        time.sleep(2)
    # Exercise the same automatic session that a new visitor gets in the local UI.
    browser = build_opener(HTTPCookieProcessor())
    local_api = "http://127.0.0.1:8080"
    with browser.open(local_api + "/auth/token/login", timeout=10):
        pass
    with browser.open(local_api + "/api/v2/dags/" + run["dag_id"], timeout=10) as response:
        if json.load(response).get("dag_id") != run["dag_id"]:
            raise ValueError("Passwordless Airflow session could not read the scheduled DAG")
    log = home / "logs" / ("dag_id=" + run["dag_id"]) / ("run_id=" + run["run_id"]) / "task_id=ingest"
    events = (json.loads(line) for line in (log / f"attempt={run['try_number']}.log").read_text().splitlines())
    receipt = json.loads("\n".join(e["event"] for e in events if e.get("logger") == "task.stdout"))
    journal = data / "warehouse.duckdb.runs.sqlite"
    with sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True) as trace:
        event = trace.execute("SELECT facts FROM events WHERE run=? AND event='finished'", (receipt["run"],)).fetchone()
    if not event or json.loads(event[0]).get("publication") != "committed":
        raise ValueError("Matching delivery has no committed terminal event")
    with duckdb.connect(str(data / "warehouse.duckdb"), read_only=True) as con:
        marker = con.execute("SELECT pipeline_id,row_count FROM pipeline_publications WHERE run_id=?",
                             [receipt["run"]]).fetchone()
        values = con.execute("SELECT site,reading_count,peak_temp FROM published_equipment ORDER BY site").fetchall()
    if marker != ("equipment", 2) or values != [("north", 2, 12), ("south", 1, -1)]:
        raise ValueError(f"Unexpected scheduled publication: {marker}, {values}")
    return dict(dag_run=run["run_id"], delivery=receipt["run"], publication="committed", rows=values)


if __name__ == "__main__":
    try:
        print(json.dumps(verify(), indent=2))
    except Exception as exc:
        sys.exit(str(exc))
