"""Airflow DAG definitions used by the verified per-product DAG entry points."""

from __future__ import annotations

import json
import subprocess
import typing
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import DAG, get_current_context, task
from airflow.sdk.exceptions import AirflowFailException, AirflowRescheduleException
from airflow.timetables.interval import CronDataIntervalTimetable


def make_dag(
    name: str,
    stage: str,
    settings: dict[str, typing.Any],
    *,
    retry: dict[str, typing.Any] | None = None,
    file_watch: dict[str, typing.Any] | None = None,
) -> typing.Any:
    """Run a single product stage and hand its original delivery to the immediate successor."""
    retry = retry or {}
    successor = {"raw": "trusted", "trusted": "refined", "refined": None}[stage]
    if stage == "raw":
        schedule = CronDataIntervalTimetable(settings["cron"], timezone=settings["timezone"])
    else:
        predecessor = "raw" if stage == "trusted" else "trusted"
        if settings != {"upstream_dag": f"{name}_{predecessor}", "on": "success"}:
            raise ValueError(f"Invalid upstream DAG for {name}_{stage}")
        schedule = None
    with DAG(
        dag_id=f"{name}_{stage}",
        schedule=schedule,
        start_date=pendulum.datetime(2025, 1, 1, tz="UTC"),
        catchup=False,
        max_active_runs=1,
        default_args={
            "retries": retry.get("count", 2),
            "retry_delay": timedelta(seconds=retry.get("delay_seconds", 20)),
            "retry_exponential_backoff": retry.get("exponential_backoff", False),
        },
        is_paused_upon_creation=False,
        tags=["watermark", name, stage],
    ) as dag:

        @task(task_id=stage, multiple_outputs=True)
        def execute() -> dict[str, typing.Any]:
            """Use the isolated factory runtime, forwarding only the verified raw-run token."""
            context = get_current_context()
            upstream = (context["dag_run"].conf or {}).get("watermark")
            end = context.get("data_interval_end") if stage == "raw" else None
            if file_watch and end is None:
                raise AirflowFailException("Watched inputs require a scheduled data interval end")
            completed = subprocess.run(
                [
                    "/home/airflow/factory-venv/bin/python",
                    "-m",
                    "pipelines.common.release",
                    "product",
                    name,
                    stage,
                    context["run_id"],
                    str(context["ti"].try_number),
                    json.dumps(upstream),
                    *([end.isoformat()] if end is not None else []),
                ],
                cwd="/opt/factory",
                stdout=subprocess.PIPE,
                text=True,
                check=True,
            )
            token = json.loads(completed.stdout)
            if token.get("file_pending"):
                # Rescheduling frees the executor slot and preserves this raw attempt.
                raise AirflowRescheduleException(pendulum.now("UTC") + timedelta(seconds=15))
            if "file_cutoff" in token:
                raise AirflowFailException(token["file_cutoff"])
            return {"token": token, "next_run": "watermark__" + token["delivery"]}

        output = execute()
        if successor:
            TriggerDagRunOperator(
                task_id=f"trigger_{successor}",
                trigger_dag_id=f"{name}_{successor}",
                trigger_run_id=output["next_run"],
                conf={"watermark": output["token"]},
                skip_when_already_exists=True,
            )
    return dag
