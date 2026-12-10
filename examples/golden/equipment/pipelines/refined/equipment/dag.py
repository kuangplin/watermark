"""Airflow DAG for the refined_equipment product."""
from environment.product_dags import make_dag

dag = make_dag("equipment", "refined", {'upstream_dag': 'equipment_trusted', 'on': 'success'})
