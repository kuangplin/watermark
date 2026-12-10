"""One scheduled delivery uses the same CLI, transaction and telemetry as local ingestion."""
from datetime import timedelta
import subprocess

import pendulum
from airflow.sdk import dag, get_current_context, task
from airflow.timetables.interval import CronDataIntervalTimetable


@dag(dag_id="pipeline_delivery", schedule=CronDataIntervalTimetable("0 0 * * *", timezone="UTC"),
     start_date=pendulum.datetime(2025, 1, 1, tz="UTC"), catchup=False, max_active_runs=1,
     is_paused_upon_creation=False, tags=["pipeline-lab"])
def pipeline_delivery():
    @task(retries=2, retry_delay=timedelta(seconds=20))
    def ingest():
        context = get_current_context()
        subprocess.run(["/home/airflow/factory-venv/bin/python", "-m", "environment.release",
                        context["dag"].dag_id, context["run_id"], str(context["ti"].try_number)], cwd="/opt/factory", check=True)

    ingest()


pipeline_delivery()
