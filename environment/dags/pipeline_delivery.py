"""One scheduled delivery uses the same CLI, transaction and telemetry as local ingestion."""
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pendulum
from airflow.sdk import dag, task
from airflow.timetables.interval import CronDataIntervalTimetable


@dag(dag_id="pipeline_delivery", schedule=CronDataIntervalTimetable("0 0 * * *", timezone="UTC"),
     start_date=pendulum.datetime(2025, 1, 1, tz="UTC"), catchup=False, max_active_runs=1,
     is_paused_upon_creation=False, tags=["pipeline-lab"])
def pipeline_delivery():
    @task(retries=2, retry_delay=timedelta(seconds=20))
    def ingest():
        data = Path(os.environ["LAB_DATA"])
        release = json.loads((data / "release.json").read_text())
        source = data / "inputs" / release["input"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != release["sha256"]:
            raise ValueError("Scheduled input differs from its verified release")
        subprocess.run(["/home/airflow/factory-venv/bin/python", "/opt/factory/cli.py",
                        "--workspace", str(data / "workspace"), "ingest", release["pipeline"],
                        str(source), str(data / "warehouse.duckdb")], check=True)

    ingest()


pipeline_delivery()
