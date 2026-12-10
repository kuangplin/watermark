# Build the pipeline Python environment on the Airflow image pinned in versions.env.
ARG AIRFLOW_IMAGE
FROM ${AIRFLOW_IMAGE}
USER airflow
COPY requirements.txt /tmp/factory-requirements.txt
RUN python -m venv /home/airflow/factory-venv && \
    /home/airflow/factory-venv/bin/pip install --no-cache-dir -r /tmp/factory-requirements.txt && \
    /home/airflow/factory-venv/bin/pip check

# The Watermark launcher publishes the UI on the host loopback interface.
ENV AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS=True
