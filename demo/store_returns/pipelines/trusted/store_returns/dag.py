"""Airflow DAG for the trusted_store_returns product."""

from pipelines.common.product_dags import make_dag

dag = make_dag(
    "store_returns",
    "trusted",
    {
        "upstream_dag": "store_returns_raw",
        "on": "success",
    },
)
