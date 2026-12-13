"""Single-run Airflow exercise. No recurring activation."""

from airflow import DAG
from airflow.operators.bash import BashOperator
from pendulum import datetime

with DAG(
    "department_review",
    start_date=datetime(2026, 1, 1, tz="UTC"),
    schedule="@once",
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
) as dag:
    BashOperator(
        task_id="verify_and_publish",
        bash_command='cd "$DEPARTMENT" && exec ../../.venv/bin/python run.py',
        retries=1,
    )
