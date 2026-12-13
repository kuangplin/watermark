#!/bin/bash
set -eu
cd "$(dirname "$0")"
export DEPARTMENT="$PWD" AIRFLOW_HOME="$(mktemp -d)" AIRFLOW__CORE__LOAD_EXAMPLES=False AIRFLOW__CORE__EXECUTE_TASKS_NEW_PYTHON_INTERPRETER=True
export AIRFLOW__CORE__TASK_RUNNER=mac_runner.ExecRunner PYTHONPATH="$PWD:${PYTHONPATH:-}"
echo "$AIRFLOW_HOME"
mkdir -p "$AIRFLOW_HOME/dags"
cp schedule.py "$AIRFLOW_HOME/dags/"
airflow db migrate
airflow scheduler --skip-serve-logs -n 45
airflow dags list-runs -d department_review
