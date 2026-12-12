#!/usr/bin/env bash
# Start the local Airflow service and Watermark Console against the same persistent workspace.
set -euo pipefail
factory_python=/home/airflow/factory-venv/bin/python
# Older containers have immutable LAB_* settings; recreated containers may mount their original volume.
if [[ -z ${WATERMARK_DATA:-} ]]; then
    if [[ -n ${LAB_DATA:-} ]]; then
        WATERMARK_DATA=$LAB_DATA
    elif [[ -d /opt/airflow/lab && ! -d /opt/airflow/watermark ]]; then
        WATERMARK_DATA=/opt/airflow/lab
    elif [[ -d /opt/airflow/lab && -d /opt/airflow/watermark ]]; then
        echo 'Two data directories exist. Set WATERMARK_DATA to the intended directory.' >&2
        exit 1
    else
        WATERMARK_DATA=/opt/airflow/watermark
    fi
fi
export WATERMARK_DATA
export AIRFLOW__CORE__DEFAULT_TIMEZONE=America/New_York
export PYTHONPATH="/opt/factory${PYTHONPATH:+:$PYTHONPATH}"
export AIRFLOW__CORE__DAGS_FOLDER="$WATERMARK_DATA/airflow-dags"
export AIRFLOW__CORE__PLUGINS_FOLDER=/opt/factory/environment/plugins
export WATERMARK_AIRFLOW_URL="${WATERMARK_AIRFLOW_URL:-${LAB_AIRFLOW_URL:-http://127.0.0.1:8080}}"
export PIPE_STATE_DIR="${PIPE_STATE_DIR:-$WATERMARK_DATA/controller}"
if [[ ${1:-} == verify ]]; then
    case ${2:-equipment} in
        equipment | store_returns) exec "$factory_python" "/opt/factory/demo/${2:-equipment}/check_schedule.py" ;;
        *)
            echo "Unknown scheduled demo: $2" >&2
            exit 2
            ;;
    esac
fi
if [[ ${1:-} == project ]]; then
    (cd /opt/factory && "$factory_python" -m watermark_project.scheduler)
else
    (cd /opt/factory && "$factory_python" -m demo.equipment.setup)
    (cd /opt/factory && "$factory_python" -m demo.store_returns.setup)
fi
product_data="$WATERMARK_DATA/products"
(cd /opt/factory && exec "$factory_python" -m watermark_console --bind 0.0.0.0 --port 58175 \
    --workspace "$product_data/workspace" --database "$product_data/warehouse.duckdb") &
console_pid=$!
(cd /opt/factory && exec "$factory_python" -m pipelines.common.sla_monitor) &
monitor_pid=$!
theme=$(</opt/factory/environment/airflow-theme.json)
AIRFLOW__API__THEME="$theme" airflow standalone &
scheduler=$!
trap 'kill "$console_pid" "$scheduler" "$monitor_pid" 2>/dev/null || true; wait || true' EXIT
trap 'exit 0' TERM INT
wait -n "$console_pid" "$scheduler" "$monitor_pid"
