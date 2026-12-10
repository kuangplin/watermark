"""Airflow DAG for the trusted_equipment product."""
from environment.product_dags import make_dag

dag = make_dag("equipment", "trusted", {'upstream_dag': 'equipment_raw', 'on': 'success'})
