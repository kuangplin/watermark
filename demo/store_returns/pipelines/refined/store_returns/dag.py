"""Airflow DAG for the refined_store_returns product."""

from pipelines.common.product_dags import make_dag

dag = make_dag(
    "store_returns",
    "refined",
    {
        "upstream_dag": "store_returns_trusted",
        "on": "success",
    },
)
