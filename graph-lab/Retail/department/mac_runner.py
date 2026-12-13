"""Airflow 2.10.5 compatibility for this Mac's system Python."""

from airflow.task.task_runner.standard_task_runner import StandardTaskRunner


class ExecRunner(StandardTaskRunner):
    def _start_by_fork(self) -> object:
        return self._start_by_exec()
