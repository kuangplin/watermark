"""Airflow DAG for the refined_equipment product."""

from pipelines.common.product_dags import make_dag

dag = make_dag(
    "equipment",
    "refined",
    {
        "upstream_dag": "equipment_trusted",
        "on": "success",
    },
)
