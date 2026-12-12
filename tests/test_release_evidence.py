"""Prove the boundaries between capture, publication, scheduled deadlines and replay."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from adapters.duckdb_analytics import connect
from harness.metadata import parse_yaml, yaml_text
from pipelines.common import completion, release
from watermark_project import operations, project
from watermark_project.replay import backfill


class ReleaseEvidenceTests(unittest.TestCase):
    """Use a real watched source, catalog and warehouse for each scenario."""

    def setUp(self):
        """Keep only the independent verifier out of these delivery-specific tests."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.data = self.root / ".watermark/staging"
        self.name = "sensors"
        self.database = release.product_paths(self.data)[1]
        self.inbox = self.data / "inbox" / self.name
        self.inbox.mkdir(parents=True)
        project.initialize(self.root)
        project.scaffold(self.root, self.name, "equipment")
        declaration = self.root / "pipelines/sensors/pipeline.yaml"
        config = parse_yaml(declaration.read_text())
        config.update(
            input="watched", stages={"raw": {"file_watch": {"pattern": "%Y%m%d.csv", "deadline_seconds": 900}}}
        )
        declaration.write_text(yaml_text(config))
        self.plan = project.compile_plan(self.root, self.name)
        self.limit = 1048576
        self.package = operations.candidate(self.plan, self.limit)
        with patch.object(release, "verify_snapshot", return_value={"passed": True}):
            self.key = operations.deploy(self.data, self.name, self.package, self.limit)["release_id"]

    def deliver(self, day, rows):
        """Bind each date and its input to a repeatable manual run ID."""
        (self.inbox / f"202601{day:02}.csv").write_text("reading_id,site,temperature\n" + rows)
        return operations.run(self.data, self.name, run_id=f"test-{day}", interval=f"2026-01-{day:02}T00:00:00+00:00")

    def test_new_failed_raw_capture_blocks_confirmation_but_keeps_report(self):
        """The previous good report remains readable without proving the newer capture."""
        self.deliver(1, "a,north,1\n")
        old = operations.confirm(self.data, self.name, self.key)
        with self.assertRaisesRegex(ValueError, "Invalid temperature"):
            self.deliver(2, "b,south,invalid\n")
        with self.assertRaisesRegex(ValueError, "confirmed"):
            operations.verify_target(self.data, self.plan, self.limit)
        status = operations.status(self.root, self.data, self.name, self.limit)
        self.assertEqual(status["report"], old)
        self.assertEqual((status["generation"], status["report_generation"]), (2, 1))
        self.deliver(3, "b,south,2\n")
        self.assertEqual(operations.confirm(self.data, self.name, self.key)["row_count"], 2)

    def delayed_first_capture(self):
        """Commit a later batch before the first raw transaction succeeds on retry."""
        with patch("pipelines.common.product_runtime._execute", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                self.deliver(1, "a,north,1\n")
        self.deliver(2, "b,south,2\n")
        self.deliver(1, "replacement,ignored,10\n")
        with connect(self.database, read_only=True) as reader:
            self.assertEqual(reader.execute("SELECT site FROM refined_sensors").fetchall(), [("south",)])
            self.assertEqual(
                reader.execute("SELECT site FROM raw_sensors ORDER BY site").fetchall(), [("north",), ("south",)]
            )

    def test_late_raw_retry_is_unreported_until_a_new_generation(self):
        """A report omitting a late raw append cannot authorize a promotion."""
        self.delayed_first_capture()
        with self.assertRaisesRegex(ValueError, "confirmed"):
            operations.confirm(self.data, self.name, self.key)
        self.deliver(3, "")
        self.assertEqual(operations.confirm(self.data, self.name, self.key)["row_count"], 2)

    def test_replay_must_not_invent_a_different_history(self):
        """Replaying in generation order must stop before publishing a changed raw baseline."""
        self.delayed_first_capture()
        with self.assertRaisesRegex(ValueError, "history.*generation 2"):
            backfill(self.data, self.name, 2, 2, self.limit)
        self.deliver(3, "")
        proof = backfill(self.data, self.name, 3, 3, self.limit)
        self.assertEqual(proof["reports"][0]["rows"], 2)

    def test_manual_interval_does_not_satisfy_scheduled_deadline(self):
        """A manual watched-file lookup cannot certify scheduled completion."""
        self.deliver(1, "a,north,1\n")
        ledger = self.data / completion.DB
        if ledger.exists():
            with closing(sqlite3.connect(ledger)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM commits").fetchone(), (0,))

    def test_absent_interval_cannot_be_replaced_on_retry(self):
        """A run without an interval must never be credited to an arbitrary later deadline."""
        self.assertIsNone(release.run_interval(self.data, "demo_raw", "manual"))
        with self.assertRaisesRegex(ValueError, "interval differs"):
            release.run_interval(self.data, "demo_raw", "manual", "2026-02-01T00:00:00+00:00")

    def test_backfill_rejects_missing_excessive_and_altered_history(self):
        """Replay must validate the full prefix, even when only a later report is requested."""
        self.deliver(1, "a,north,1\n")
        self.deliver(2, "b,south,2\n")
        for first, last, limit, message in (
            (0, 1, self.limit, "positive"),
            (2, 1, self.limit, "positive"),
            (2, 3, self.limit, "missing"),
            (2, 2, len((self.inbox / "20260102.csv").read_bytes()), "max_input_bytes"),
        ):
            with self.subTest(first=first, last=last), self.assertRaisesRegex(ValueError, message):
                backfill(self.data, self.name, first, last, limit)
        with connect(self.database) as db:
            db.execute("UPDATE watermark_state.deliveries SET payload='changed' WHERE generation=1")
        with self.assertRaisesRegex(ValueError, "integrity.*generation 1"):
            backfill(self.data, self.name, 2, 2, self.limit)

    def test_backfill_needs_its_own_read_confirmation(self):
        """A live report cannot prove that a separate replay database is readable."""
        self.deliver(1, "a,north,1\n")
        with patch("watermark_project.replay.read_publication", return_value=False):
            with self.assertRaisesRegex(ValueError, "read confirmation"):
                backfill(self.data, self.name, 1, 1, self.limit)
        self.assertEqual(operations.confirm(self.data, self.name, self.key)["row_count"], 1)

    def test_missing_target_and_rollback_evidence(self):
        """Fail before execution when a target lacks a release, interval or compatible predecessor."""
        empty = self.root / ".watermark/production"
        with self.assertRaisesRegex(ValueError, "Deploy"):
            operations.run(empty, self.name)
        with self.assertRaisesRegex(ValueError, "interval-end"):
            operations.run(self.data, self.name)
        for target in (empty, self.data):
            with self.assertRaisesRegex(ValueError, "No previous"):
                operations.previous(target, self.name)
        with self.assertRaisesRegex(ValueError, "max_input_bytes"):
            operations.deploy(self.data, self.name, (self.package[0], b"abc"), 2)
