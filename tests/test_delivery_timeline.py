"""Timeline joins always use the selected delivery, execution and Airflow task identities."""

from __future__ import annotations

import json
import subprocess
import sys
import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.duckdb_analytics import connect
from harness.contracts import read_contract
from harness.telemetry import DeliveryTrace
from pipelines.common.product_runtime import run_stage
from pipelines.common.release import product_token
from watermark_console.server import Watermark
from watermark_console.timeline import stage_timeline

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "demo/equipment"


def event(
    stage: str, kind: typing.Any, n: typing.Any, execution: typing.Any = None, run: str = "A", **facts: object
) -> dict[str, typing.Any]:
    """Create a timestamped journal event with explicit run and execution identity."""
    return dict(stage=stage, event=kind, run=run, at=f"2026-01-01T01:00:{n:02}+00:00", execution_id=execution, **facts)


class TimelineTests(unittest.TestCase):
    """Keep overlapping attempts and unfinished retries distinct in the timeline."""

    def test_overlap_failed_and_successful_attempts_and_unfinished_retry(self) -> None:
        """Keep each overlapping attempt's outcome and leave untouched stages pending."""
        events = [
            event("raw", "stage_started", 1, "one"),
            event("raw", "stage_started", 2, "two"),
            event("raw", "stage_started", 2, "other", run="B"),
            event("raw", "stage_failed", 3, "one", expected=0, actual=1, rule="key_conflict"),
            event("raw", "failed", 4, "one", error_type="QualityError"),
            event("raw", "stage_completed", 5, "two", actual_rows=3, duration_ms=110),
            event("raw", "layer_committed", 6, "two", publication="pending"),
            event("trusted", "stage_started", 7, "crashed"),
        ]
        raw, trusted, refined = stage_timeline(events, "A")
        self.assertEqual([raw["status"], trusted["status"], refined["status"]], ["completed", "unfinished", "pending"])
        first, second = raw["attempts"]
        self.assertEqual([first["execution_id"], second["execution_id"]], ["one", "two"])
        self.assertEqual(first["failure"], dict(rule="key_conflict", expected=0, actual=1, error_type="QualityError"))
        self.assertEqual(second["metrics"], dict(actual_rows=3, publication="pending"))
        self.assertEqual(second["duration_ms"], 110)
        self.assertIsNone(trusted["attempts"][0]["ended"])
        self.assertEqual(refined["attempts"], [])

    def test_attempts_without_execution_ids_are_kept_in_journal_order(self) -> None:
        """Preserve recorded order for older journal entries that lack execution identifiers."""
        old = [
            event("intake", "started", 1),
            event("raw", "stage_started", 2),
            event("intake", "started", 3),
            event("raw", "stage_started", 4),
            event("raw", "stage_completed", 5),
            event("raw", "layer_committed", 6),
        ]
        raw, trusted, refined = stage_timeline(old, "A")
        self.assertEqual([a["status"] for a in raw["attempts"]], ["unfinished", "completed"])
        self.assertTrue(all(a["airflow"] is None and a["execution_id"] is None for a in raw["attempts"]))
        self.assertEqual([trusted["status"], refined["status"]], ["pending", "pending"])

    def test_dag_selection_and_retry_evidence_outside_recent_page(self) -> None:
        """Retrieve an explicitly selected Airflow run even after it leaves the recent history page."""
        with TemporaryDirectory() as temp:
            work = Path(temp)
            db = work / "warehouse.duckdb"
            source = work / "input.csv"
            source.write_text("reading_id,site,temperature\nr1,north,sensitive-bad-value\n")
            contract = read_contract(EXAMPLE / "contracts/equipment/contract.yaml")
            ref = dict(
                dag_id="equipment_raw",
                run_id="scheduled-X",
                task_id="raw",
                try_number=1,
            )
            for attempt in (1, 2):
                with self.assertRaises(ValueError) as caught:
                    run_stage(
                        EXAMPLE,
                        contract,
                        db,
                        "raw",
                        "X",
                        "rev",
                        source,
                        airflow={**ref, "try_number": attempt},
                    )
            for _ in range(35):
                DeliveryTrace(db, source, "other")
            viewer = Watermark(work, db)
            result = viewer.deliveries(dag_id="equipment_raw", dag_run_id="scheduled-X")
            self.assertEqual(
                (result["run"], result["delivery"]),
                (getattr(caught.exception, "pipeline_run"), "X"),
            )
            attempts = result["timeline"][0]["attempts"]
            self.assertEqual([a["airflow"]["try_number"] for a in attempts], [1, 2])
            self.assertNotEqual(attempts[0]["execution_id"], attempts[1]["execution_id"])
            self.assertEqual([a["failure"]["rule"] for a in attempts], ["input_type", "input_type"])
            self.assertEqual(attempts[1]["failure"]["expected"], "BIGINT")
            self.assertNotIn("sensitive-bad-value", json.dumps(result))
            for pair in [("other_raw", "scheduled-X"), ("equipment_raw", "unknown")]:
                missing = viewer.deliveries(dag_id=pair[0], dag_run_id=pair[1])
                self.assertIsNone(missing["run"])
                self.assertEqual(missing["timeline"], [])

    def test_interleaved_real_deliveries_keep_recovered_and_incomplete_attempts_separate(self) -> None:
        """Keep retry evidence scoped to its own delivery when two runs interleave."""
        with TemporaryDirectory() as temp:
            work = Path(temp)
            db = work / "warehouse.duckdb"
            contract = read_contract(EXAMPLE / "contracts/equipment/contract.yaml")
            for delivery in ("A", "B"):
                run_stage(EXAMPLE, contract, db, "raw", delivery, "rev", EXAMPLE / "input.csv")
            token = dict(dag_id="equipment_trusted", run_id="watermark__A", task_id="trusted")

            def interrupt() -> None:
                """Simulate transient storage failure during a traced operation."""
                raise RuntimeError("transient storage interruption")

            with self.assertRaises(RuntimeError):
                run_stage(
                    EXAMPLE,
                    contract,
                    db,
                    "trusted",
                    "A",
                    "rev",
                    before_commit=interrupt,
                    airflow={**token, "try_number": 1},
                )
            run_stage(EXAMPLE, contract, db, "trusted", "B", "rev")
            run_stage(EXAMPLE, contract, db, "refined", "B", "rev")
            run_stage(EXAMPLE, contract, db, "trusted", "A", "rev", airflow={**token, "try_number": 2})
            result = Watermark(work, db).deliveries(dag_id=token["dag_id"], dag_run_id=token["run_id"])
            self.assertEqual(result["delivery"], "A")
            self.assertEqual({e["delivery"] for e in result["events"]}, {"A"})
            _, trusted, refined = result["timeline"]
            self.assertEqual([a["status"] for a in trusted["attempts"]], ["failed", "completed"])
            self.assertEqual(trusted["attempts"][0]["failure"]["error_type"], "RuntimeError")
            self.assertEqual(trusted["attempts"][1]["metrics"]["actual_rows"], 3)
            self.assertEqual(refined["status"], "pending")

    def test_process_death_leaves_its_attempt_unfinished_after_retry(self) -> None:
        """Preserve an unfinished attempt after a later process successfully retries the stage."""
        with TemporaryDirectory() as temp:
            work = Path(temp)
            db = work / "warehouse.duckdb"
            script = """
import os, sys
from pathlib import Path
from harness.contracts import read_contract
from pipelines.common.product_runtime import run_stage
example = Path(sys.argv[1])
run_stage(example, read_contract(example / 'contracts/equipment/contract.yaml'), Path(sys.argv[2]), 'raw',
          'interrupted', 'rev', example / 'input.csv', before_commit=lambda: os._exit(81))
"""
            child = subprocess.run(
                [sys.executable, "-c", script, str(EXAMPLE), str(db)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(child.returncode, 81, child.stderr)
            result = run_stage(
                EXAMPLE,
                read_contract(EXAMPLE / "contracts/equipment/contract.yaml"),
                db,
                "raw",
                "interrupted",
                "rev",
                EXAMPLE / "input.csv",
            )
            group = Watermark(work, db).deliveries(result["run"])["timeline"][0]
            dead, retried = group["attempts"]
            self.assertEqual((dead["status"], dead["ended"]), ("unfinished", None))
            self.assertEqual(retried["status"], "completed")
            self.assertNotEqual(dead["execution_id"], retried["execution_id"])

    def test_older_product_dag_selection_from_immutable_delivery(self) -> None:
        """Recover an older DAG selection through its immutable product delivery token."""
        with TemporaryDirectory() as temp:
            work = Path(temp)
            db = work / "warehouse.duckdb"
            token = product_token("weather_raw", "scheduled/42", "r")
            with connect(db) as con:
                con.execute("CREATE SCHEMA watermark_state")
                con.execute("CREATE TABLE watermark_state.deliveries(run_id UUID, product TEXT, delivery TEXT)")
                con.execute(
                    "INSERT INTO watermark_state.deliveries VALUES (?, ?, ?)",
                    ["11111111-0000-4000-8888-000000000001", "weather", token["delivery"]],
                )
            viewer = Watermark(work, db)
            run = "11111111-0000-4000-8888-000000000001"
            trace = DeliveryTrace(db, work / "input", "weather", run_id=run)
            with trace.step("raw"):
                pass
            trace.mark("layer_committed", publication="pending")
            for dag, external in (
                ("weather_raw", "scheduled/42"),
                ("weather_trusted", "watermark__" + token["delivery"]),
            ):
                self.assertEqual(viewer.deliveries(dag_id=dag, dag_run_id=external)["run"], run)
            self.assertIsNone(
                viewer.deliveries(dag_id="wrong_refined", dag_run_id="watermark__" + token["delivery"])["run"]
            )
