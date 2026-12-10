"""Airflow DAG for the raw_equipment product."""
from environment.product_dags import make_dag

dag = make_dag("equipment", "raw", {'cron': '0 0 * * *', 'timezone': 'UTC'})
