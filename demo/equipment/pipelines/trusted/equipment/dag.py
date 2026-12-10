"""Airflow DAG for the trusted_equipment product."""

from pipelines.common.product_dags import make_dag

dag = make_dag(
    "equipment",
    "trusted",
    {
        "upstream_dag": "equipment_raw",
        "on": "success",
    },
)
