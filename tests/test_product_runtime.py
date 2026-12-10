"""Cross-process layer handoffs, immutable batches and transactional visibility."""

from __future__ import annotations

import json
import select
import subprocess
import sys
import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.duckdb_analytics import connect, reconcile_publication
from harness.telemetry import journal_for, read_events, summaries
from pipelines.common.errors import QualityError
from pipelines.common.product_runtime import run_stage

ROOT = Path(__file__).resolve().parents[1]
CHILD_STAGE = """
import json, os, sys
from pathlib import Path
from pipelines.common.product_runtime import run_stage
work = Path(sys.argv[1])
run_stage(work, json.loads(sys.argv[2]), work/'warehouse.duckdb', sys.argv[3], 'A', 'one',
          work/'source.csv', before_commit=(lambda: os._exit(79)) if sys.argv[4] == 'crash' else None)
"""


class ProductRuntimeTests(unittest.TestCase):
    """Exercise sensor layer isolation, replay and transaction boundaries."""

    def test_reader_writer_process_orderings(self) -> None:
        """Readers and writers wait until the conflicting connection closes in either order."""
        from watermark_console.server import Watermark

        child = """
import sys
from pathlib import Path
from adapters.duckdb_analytics import connect
from watermark_console.server import Watermark
db = Path(sys.argv[1])
print("ready", flush=True)
if sys.argv[2] == "writer":
    with connect(db) as con:
        con.execute("INSERT INTO refined_sample VALUES (2)")
else:
    assert Watermark(db.parent, db).tables("refined_sample", 0)["rows"] == [[1]]
print("done", flush=True)
"""
        with connect(self.db) as con:
            con.execute("CREATE TABLE refined_sample AS SELECT 1 AS id")
        for mode in ("reader", "writer"):
            with self.subTest(contender=mode):
                holder = connect(self.db, read_only=mode == "writer")
                with subprocess.Popen(
                    [sys.executable, "-c", child, str(self.db), mode],
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                ) as process:
                    try:
                        with holder:
                            assert process.stdout is not None
                            self.assertTrue(select.select([process.stdout], [], [], 10)[0])
                            self.assertEqual(process.stdout.readline().strip(), "ready")
                            self.assertFalse(
                                select.select([process.stdout], [], [], 0.5)[0],
                                "contender did not wait",
                            )
                        output, errors = process.communicate(timeout=10)
                        self.assertEqual(process.returncode, 0, errors)
                        self.assertEqual(output.strip(), "done")
                    finally:
                        process.kill()
        self.assertEqual(
            Watermark(self.work, self.db).tables("refined_sample", 0)["rows"],
            [[1], [2]],
        )

    def setUp(self) -> None:
        """Create a sensor CSV and install all three layer definitions."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.db = self.work / "warehouse.duckdb"
        self.source = self.work / "source.csv"
        self.source.write_text("device,reading\nx,11\n")
        columns = {"device": "VARCHAR", "reading": "BIGINT"}
        output = {"device": "VARCHAR", "peak": "BIGINT"}
        self.contract = dict(
            id="sensors",
            source={"kind": "csv"},
            columns=columns,
            key=["device"],
            output=dict(columns=output, key=["device"]),
        )
        for stage, source, projection in (
            ("raw", "incoming", "*"),
            ("trusted", "raw", "DISTINCT *"),
            ("refined", "trusted", "device, reading AS peak"),
        ):
            destination = stage + "_sensors"
            cols = output if stage == "refined" else columns
            definitions = ", ".join(f'"{c}" {t} NOT NULL' for c, t in cols.items())
            self.write(stage, "ddl", f'CREATE TABLE IF NOT EXISTS "{destination}" ({definitions});')
            self.write(stage, "transform", f'SELECT {projection} FROM "{source}_sensors";')
            self.write(stage, "checks", f'SELECT * FROM "{destination}" WHERE false;')

    def write(self, stage: str, file: typing.Any, sql: str) -> None:
        """Replace one sensor layer artifact with scenario-specific SQL."""
        path = self.work / "pipelines" / stage / "sensors" / (file + ".sql")
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(sql)

    def stage(self, stage: str, delivery: str = "A", release: str = "one", **kwargs: typing.Any) -> typing.Any:
        """Run a sensor stage with the selected delivery and release."""
        return run_stage(
            self.work,
            self.contract,
            self.db,
            stage,
            delivery,
            release,
            self.source if stage == "raw" else None,
            **kwargs,
        )

    def query(self, sql: str) -> typing.Any:
        """Read persisted stage evidence from a separate warehouse connection."""
        with connect(self.db) as con:
            return con.execute(sql).fetchall()

    def test_trusted_conflict_identifies_failing_operation(self) -> None:
        """Attach conflict evidence to trusted verification before the transaction reaches commit."""
        self.source.write_text("device,reading\nx,11\nx,12\n")
        run = self.stage("raw")["run"]
        with self.assertRaises(QualityError):
            self.stage("trusted")
        events = read_events(journal_for(self.db), run)
        (failure,) = [e for e in events if e["event"] == "operation_failed"]
        self.assertEqual(
            (failure["stage"], failure["operation"], failure["rule"], failure["expected"], failure["actual"]),
            ("trusted", "Check immutable keys and snapshot facts", "key_conflict", 0, 1),
        )
        self.assertFalse(any(e["stage"] == "trusted" and e.get("operation") == "Commit checked layer" for e in events))

    def test_independent_delivery_snapshots_and_out_of_order_retries(self) -> None:
        """Keep earlier snapshots stable across interleaved deliveries and reject a mismatched release."""
        first = self.stage("raw")
        history = summaries(read_events(journal_for(self.db), first["run"]))
        reconcile_publication(self.db, history)
        self.assertEqual(history[0]["publication"], "pending")
        self.source.write_text("device,reading\ny,12\n")
        for stage in ("raw", "trusted", "refined"):
            latest = self.stage(stage, "B", "two")
            self.assertEqual(latest["row_count"], 2)
        for stage in ("trusted", "refined"):
            delayed = self.stage(stage)
            self.assertEqual((delayed["run"], delayed["row_count"]), (first["run"], 1))
            self.assertEqual(delayed, self.stage(stage))
        history = summaries(read_events(journal_for(self.db), first["run"]))
        reconcile_publication(self.db, history)
        self.assertEqual(history[0]["publication"], "superseded")
        self.assertEqual(delayed["publication"], "superseded")
        self.assertEqual(self.query("SELECT * FROM trusted_sensors ORDER BY device"), [("x", 11), ("y", 12)])
        self.assertEqual(self.query("SELECT * FROM refined_sensors ORDER BY device"), [("x", 11), ("y", 12)])
        self.assertEqual(self.query("SELECT run_id::VARCHAR FROM pipeline_publications"), [(latest["run"],)])
        self.assertEqual(
            self.query("SELECT table_name FROM information_schema.tables WHERE table_schema='main' ORDER BY 1"),
            [("pipeline_publications",), ("raw_sensors",), ("refined_sensors",), ("trusted_sensors",)],
        )
        self.source.unlink()
        self.assertEqual(first, self.stage("raw"))
        with self.assertRaisesRegex(ValueError, "different release"):
            self.stage("raw", release="two")

    def test_late_raw_completion_appends_once_and_preserves_original_baseline(self) -> None:
        """Append a resumed raw batch once while retaining the snapshot established for each delivery."""

        def interrupt() -> None:
            """Raise an interruption before the raw stage can commit."""
            raise RuntimeError("interrupted raw")

        with self.assertRaisesRegex(RuntimeError, "interrupted raw"):
            self.stage("raw", before_commit=interrupt)
        self.source.write_text("device,reading\ny,12\n")
        for stage in ("raw", "trusted", "refined"):
            self.stage(stage, "B")
        for stage in ("raw", "trusted", "refined"):
            old = self.stage(stage)
            self.assertEqual(old["row_count"], 1)
        self.assertEqual(old["publication"], "superseded")
        self.assertEqual(self.query("SELECT * FROM raw_sensors ORDER BY device"), [("x", 11), ("y", 12)])
        self.assertEqual(self.query("SELECT * FROM refined_sensors"), [("y", 12)])
        self.source.write_text("device,reading\nz,13\n")
        for stage in ("raw", "trusted", "refined"):
            self.assertEqual(self.stage(stage, "C")["row_count"], 3)

    def test_concurrent_processes_resume_same_single_commit(self) -> None:
        """Converge simultaneous processes on a single committed result per stage."""
        for stage in ("raw", "trusted", "refined"):
            processes = [
                subprocess.Popen(
                    [sys.executable, "-c", CHILD_STAGE, str(self.work), json.dumps(self.contract), stage, "commit"],
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                for _ in range(2)
            ]
            for process in processes:
                with process:
                    _, error = process.communicate(timeout=30)
                    self.assertEqual(process.returncode, 0, error.decode())
        self.assertEqual(self.query("SELECT count(*) FROM raw_sensors"), [(1,)])
        self.assertEqual(self.query("SELECT count(*) FROM pipeline_publications"), [(1,)])
        self.assertEqual(self.query("SELECT count(*) FROM watermark_state.stages"), [(3,)])

    def test_raw_replay_vs_new_delivery_and_conflict(self) -> None:
        """Separate a repeated delivery from a new conflicting input and retain the published sensor row."""
        for delivery in ("A", "B"):
            raw = self.stage("raw", delivery)
            self.assertEqual(raw, self.stage("raw", delivery))
            self.assertEqual(self.stage("trusted", delivery)["row_count"], 1)
            self.assertEqual(self.stage("refined", delivery)["row_count"], 1)
        self.assertEqual(self.query("SELECT count(*) FROM raw_sensors"), [(2,)])
        self.source.write_text("device,reading\nx,999\n")
        self.assertEqual(self.stage("raw", "C")["row_count"], 3)
        with self.assertRaises(QualityError) as caught:
            self.stage("trusted", "C")
        self.assertEqual(caught.exception.diagnostic["rule"], "key_conflict")
        with self.assertRaisesRegex(ValueError, "committed trusted"):
            self.stage("refined", "C")
        self.assertEqual(self.query("SELECT * FROM refined_sensors"), [("x", 11)])

    def test_failed_raw_retains_input_and_rolls_back(self) -> None:
        """Record the type failure while preserving frozen input and rolling back raw output."""
        payload = b"device,reading\nx,11\ny,bad\n"
        self.source.write_bytes(payload)
        for attempt in range(2):
            with self.assertRaises(ValueError) as caught:
                self.stage("raw")
            self.assertEqual(getattr(caught.exception, "diagnostic")["rule"], "input_type")
            self.source.write_text("device,reading\ny,12\n")
        self.assertEqual(self.query("SELECT payload FROM watermark_state.deliveries"), [(payload,)])
        self.assertEqual(self.query("SELECT stage FROM watermark_state.stages"), [])
        events = read_events(journal_for(self.db), getattr(caught.exception, "pipeline_run"))
        self.assertEqual(events[-1]["publication"], "not_committed")
        self.assertEqual(events[-2]["rule"], "input_type")

    def test_process_death_at_each_commit_boundary_and_pinned_retry(self) -> None:
        """Restart around each commit boundary without duplicating the publication marker."""
        for stage in ("raw", "trusted", "refined"):
            with self.subTest(stage=stage):
                crash = subprocess.run(
                    [sys.executable, "-c", CHILD_STAGE, str(self.work), json.dumps(self.contract), stage, "crash"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(crash.returncode, 79, crash.stderr)
                self.assertEqual(self.query(f"SELECT stage FROM watermark_state.stages WHERE stage='{stage}'"), [])
                self.source.write_text("device,reading\ny,18\n")
                self.assertEqual(self.stage(stage)["row_count"], 1)
        self.assertEqual(self.query("SELECT * FROM refined_sensors"), [("x", 11)])
        self.assertEqual(self.query("SELECT count(*) FROM pipeline_publications"), [(1,)])

    def test_independent_constraints_even_with_empty_checks(self) -> None:
        """Enforce output schema and grain even when the authored checks return no violations."""
        self.write("raw", "transform", "SELECT * FROM incoming_sensors WHERE false")
        with self.assertRaisesRegex(QualityError, "complete typed delivery"):
            self.stage("raw")
        self.write("raw", "transform", "SELECT * FROM incoming_sensors")
        self.stage("raw")
        self.write("trusted", "transform", "SELECT * FROM raw_sensors WHERE false")
        with self.assertRaisesRegex(QualityError, "distinct raw facts"):
            self.stage("trusted")
        self.write("trusted", "transform", "SELECT DISTINCT * FROM raw_sensors")
        self.stage("trusted")
        for model, rule in (
            ("SELECT device, reading::INTEGER AS peak FROM trusted_sensors", "output_schema"),
            ("SELECT device, NULL::BIGINT AS peak FROM trusted_sensors", "output_null"),
            ("SELECT device, reading AS peak FROM trusted_sensors, (VALUES (1), (2)) v(x)", "output_grain"),
        ):
            self.write("refined", "transform", model)
            with self.assertRaises(QualityError) as caught:
                self.stage("refined")
            self.assertEqual(caught.exception.diagnostic["rule"], rule)

    def test_stage_check_and_sql_lineage_reject_before_visibility(self) -> None:
        """Reject invalid layer checks, dependencies and DDL before exposing a stage result."""
        self.stage("raw")
        self.write("trusted", "checks", "SELECT * FROM trusted_sensors")
        with self.assertRaisesRegex(QualityError, "checks returned failing rows"):
            self.stage("trusted")
        self.write("trusted", "checks", "SELECT * FROM raw_sensors")
        with self.assertRaisesRegex(ValueError, "must read only trusted_sensors"):
            self.stage("trusted")
        self.write("trusted", "checks", "SELECT * FROM trusted_sensors WHERE false")
        self.write("trusted", "transform", "SELECT * FROM main.raw_sensors")
        with self.assertRaisesRegex(ValueError, "must read only raw_sensors"):
            self.stage("trusted")
        self.write("trusted", "ddl", 'CREATE TABLE IF NOT EXISTS "trusted_sensors" ("device" VARCHAR)')
        with self.assertRaisesRegex(ValueError, "DDL differs"):
            self.stage("trusted")


if __name__ == "__main__":
    unittest.main()
