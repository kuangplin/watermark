"""A scheduled proof follows a single DAG run independent of viewer history."""

from __future__ import annotations

import sqlite3
import tempfile
import typing
import unittest
from pathlib import Path
from unittest.mock import patch

from pipelines.common.airflow_state import recent, wait_for_scheduled


class ScheduledSelectionTests(unittest.TestCase):
    """Select a scheduled run consistently while other scheduler activity continues."""

    def setUp(self) -> None:
        """Build a minimal Airflow history database with run and task tables."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.db = sqlite3.connect(self.home / "airflow.db")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE dag_run(
                id INTEGER PRIMARY KEY, dag_id TEXT, run_id TEXT, run_type TEXT,
                state TEXT, start_date TEXT, end_date TEXT
            );
            CREATE TABLE task_instance(
                dag_id TEXT, run_id TEXT, task_id TEXT, state TEXT, try_number INTEGER
            );
        """)

    def insert(self, run: typing.Any, kind: str = "scheduled", state: str = "success") -> None:
        """Insert fixture history for the supplied scheduled run."""
        with self.db:
            self.db.execute(
                "INSERT INTO dag_run (dag_id,run_id,run_type,state) VALUES ('equipment_raw',?,?,?)", (run, kind, state)
            )
            self.db.execute("INSERT INTO task_instance VALUES ('equipment_raw',?,'raw',?,1)", (run, state))

    def test_manual_traffic_cannot_hide_scheduled_proof(self) -> None:
        """Locate scheduled proof independently of intervening manual DAG traffic."""
        self.insert("scheduled_A")
        for n in range(20):
            self.insert(f"manual_{n}", kind="manual")
        history = recent(self.home)
        self.assertEqual(len(history), 20)
        self.assertTrue(all(run["run_type"] == "manual" for run in history))
        self.assertEqual(wait_for_scheduled(self.home, timeout=0, dag="equipment_raw")["run_id"], "scheduled_A")

    def test_latest_failed_schedule_cannot_fall_back_to_an_older_success(self) -> None:
        """Report the latest scheduled failure instead of silently selecting a prior success."""
        self.insert("scheduled_A")
        self.insert("scheduled_B", state="failed")
        with self.assertRaisesRegex(ValueError, "Scheduled DAG failed: scheduled_B"):
            wait_for_scheduled(self.home, timeout=0, dag="equipment_raw")

    def test_newer_schedule_during_wait_cannot_replace_the_selected_run(self) -> None:
        """Continue waiting for the original run when the scheduler starts a newer one."""
        self.insert("scheduled_A", state="running")

        def scheduler_update(_: typing.Any) -> None:
            """Add a competing scheduled run during the history lookup."""
            self.insert("scheduled_B")
            with self.db:
                self.db.execute("UPDATE dag_run SET state='failed' WHERE run_id='scheduled_A'")

        with patch("pipelines.common.airflow_state.time.sleep", side_effect=scheduler_update) as sleep:
            with self.assertRaisesRegex(ValueError, "Scheduled DAG failed: scheduled_A"):
                wait_for_scheduled(self.home, dag="equipment_raw")
        sleep.assert_called_once()

    def test_history_follows_latest_attempt_and_matches_exact_downstream_run(self) -> None:
        """Join downstream history to the exact run and latest task attempt."""
        with self.db:
            for run in ("watermark__A", "watermark__B"):
                self.db.execute(
                    "INSERT INTO dag_run (dag_id,run_id,run_type,state) VALUES "
                    "('equipment_trusted',?,'operator_triggered','success')",
                    (run,),
                )
                self.db.executemany(
                    "INSERT INTO task_instance VALUES ('equipment_trusted',?,'trusted',?,?)",
                    [(run, "failed", 1), (run, "success", 2)],
                )
        self.assertEqual(len(recent(self.home)), 2)
        selected = wait_for_scheduled(self.home, timeout=0, dag="equipment_trusted", run_id="watermark__A")
        self.assertEqual((selected["run_id"], selected["try_number"]), ("watermark__A", 2))
