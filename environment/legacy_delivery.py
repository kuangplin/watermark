"""Deprecated Airflow entry point for retrying a bound version 1 delivery."""
from datetime import timedelta
import subprocess

import pendulum
from airflow.sdk import dag, get_current_context, task


@dag(dag_id="pipeline_delivery", schedule=None,
     description="Deprecated. Retry an existing version 1 delivery here. Use the product raw DAG for new deliveries.",
     start_date=pendulum.datetime(2025, 1, 1, tz="UTC"), catchup=False, max_active_runs=1,
     is_paused_upon_creation=False, tags=["watermark", "deprecated"])
def pipeline_delivery():
    """Expose historical tasks for replay against their original warehouse and release."""
    @task(retries=2, retry_delay=timedelta(seconds=20))
    def ingest():
        """Pass the DAG, run and attempt to the release runner so retries share the original input."""
        context = get_current_context()
        subprocess.run(["/home/airflow/factory-venv/bin/python", "-m", "environment.release",
                        context["dag"].dag_id, context["run_id"], str(context["ti"].try_number)], cwd="/opt/factory", check=True)

    ingest()


pipeline_delivery()
