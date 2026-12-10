"""Airflow DAG for the raw_store_returns product."""

from pipelines.common.product_dags import make_dag

dag = make_dag(
    "store_returns",
    "raw",
    {
        "cron": "0 * * * *",
        "timezone": "America/New_York",
    },
)
