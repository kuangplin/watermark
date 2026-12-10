#!/usr/bin/env bash
set -euo pipefail
factory_python=/home/airflow/factory-venv/bin/python
"$factory_python" /opt/factory/environment/prepare.py
"$factory_python" /opt/factory/viewer.py --bind 0.0.0.0 --port 58175 \
    --workspace "$LAB_DATA/workspace" --database "$LAB_DATA/warehouse.duckdb" &
viewer=$!
airflow standalone &
scheduler=$!
trap 'kill "$viewer" "$scheduler" 2>/dev/null || true; wait || true' EXIT
trap 'exit 0' TERM INT
wait -n "$viewer" "$scheduler"
