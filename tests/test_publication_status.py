"""Database-backed status has the same meaning in the CLI and Watermark."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import typing
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cli import main
from harness.contracts import read_contract
from harness.pipeline import connect, run_delivery
from harness.telemetry import DeliveryTrace, journal_for, read_events
from watermark_console.server import Watermark

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "demo/equipment"

# Exit the real ingestion process at the chosen side of the DuckDB COMMIT.
# Neither interruption has an opportunity to write a terminal journal event.
CRASH_AT_COMMIT = """
import os
import sys
from pathlib import Path
from harness.telemetry import DeliveryTrace
from harness.contracts import read_contract
from harness.pipeline import run_delivery

db, source, example = map(Path, sys.argv[1:4])
mark = DeliveryTrace.mark
def interrupt(trace, event, **facts):
    if (sys.argv[4] == "after" and trace.stage == "refined" and event == "operation_completed"
            and facts.get("operation") == "Commit checked layer"):
        os._exit(73)
    mark(trace, event, **facts)
DeliveryTrace.mark = interrupt
run_delivery(db, source, example, read_contract(example / "contracts/equipment/contract.yaml"),
             before_commit=(lambda: os._exit(73)) if sys.argv[4] == "before" else None)
"""


class PublicationStatusTests(unittest.TestCase):
    """Compare viewer and CLI evidence around the warehouse commit boundary."""

    def setUp(self) -> None:
        """Commit initial equipment data and isolate the execution journal."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.db = self.work / "warehouse.duckdb"
        self.source = self.work / "readings.csv"
        self.source.write_text("reading_id,site,temperature\nr4,west,24\n")
        journal = self.work / "trace.sqlite"
        env = patch.dict(os.environ, PIPE_STATE_DIR=str(self.work / "jobs"), PIPE_TRACE_DB=str(journal))
        env.start()
        self.addCleanup(env.stop)
        self.contract = read_contract(EXAMPLE / "contracts/equipment/contract.yaml")
        self.first = run_delivery(self.db, EXAMPLE / "input.csv", EXAMPLE, self.contract)
        self.viewer = Watermark(self.work, self.db)

    def assert_status(self, run: typing.Any, publication: typing.Any, evidence: typing.Any) -> None:
        """Compare a delivery's observed status across the CLI and viewer."""
        args = ["pipe", "--workspace", str(self.work), "runs", "equipment", "--database", str(self.db), "--run", run]
        output = StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(output):
            self.assertEqual(main(), 0)
        cli = json.loads(output.getvalue())[0]
        viewer = next(row for row in self.viewer.deliveries(run)["runs"] if row["run"] == run)
        self.assertEqual(viewer, cli)
        self.assertEqual((cli["publication"], cli["evidence"]), (publication, evidence))

    def interrupted(self, side: typing.Any) -> typing.Any:
        """Crash a subprocess on the selected side of the publication commit."""
        process = subprocess.run(
            [sys.executable, "-c", CRASH_AT_COMMIT, str(self.db), str(self.source), str(EXAMPLE), side],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(process.returncode, 73, process.stderr)
        events = read_events(journal_for(self.db), limit=1)
        self.assertEqual((events[-1]["stage"], events[-1]["event"]), ("refined", "operation_started"))
        return events[-1]["run"]

    def test_crash_before_commit_does_not_confirm_publication(self) -> None:
        """Report no committed publication when the process dies before the warehouse transaction completes."""
        run = self.interrupted("before")
        self.assert_status(run, "unconfirmed", "No committed publication marker observed")
        with connect(self.db) as reader:
            self.assertEqual(
                reader.execute("SELECT count(*) FROM refined_equipment WHERE site='west'").fetchone(), (0,)
            )

    def test_crash_after_commit_confirms_publication(self) -> None:
        """Confirm a committed warehouse change even if the process dies before its journal update."""
        run = self.interrupted("after")
        self.assert_status(run, "committed", "DuckDB transaction marker")
        with connect(self.db) as reader:
            self.assertEqual(
                reader.execute("SELECT peak_temp FROM refined_equipment WHERE site='west'").fetchone(), (24,)
            )

    def test_terminal_rejection_keeps_failed_outcome(self) -> None:
        """Keep a rejected delivery visible as failed when it has no publication marker."""
        self.source.write_text("reading_id,site,temperature\nr1,north,99\n")
        with self.assertRaises(ValueError) as result:
            run_delivery(self.db, self.source, EXAMPLE, self.contract)
        self.assert_status(
            getattr(result.exception, "pipeline_run"),
            "not_committed",
            "Delivery failed without a committed publication marker",
        )

    def test_unavailable_database_cannot_confirm_journal_claim(self) -> None:
        """Return an unconfirmed state when the warehouse cannot corroborate journal evidence."""
        self.db.rename(self.work / "offline.duckdb")
        self.assert_status(self.first, "unconfirmed", "Publication marker unavailable")
        self.assertFalse(self.db.exists())
        self.db.write_bytes(b"unreadable DuckDB")
        self.assert_status(self.first, "unconfirmed", "Publication marker unavailable")

    def test_journal_claim_alone_cannot_confirm_missing_marker(self) -> None:
        """Require a transaction marker before reporting a journal-only success as committed."""
        with connect(self.db) as db:
            db.execute("DELETE FROM pipeline_publications WHERE run_id=?", [self.first])
        self.assert_status(self.first, "unconfirmed", "No committed publication marker observed")

    def test_selected_delivery_outside_latest_page_uses_marker(self) -> None:
        """Resolve an older selected run's status directly from its persisted publication marker."""
        run = self.interrupted("after")
        for _ in range(30):
            DeliveryTrace(self.db, self.source, "equipment")
        self.assert_status(run, "committed", "DuckDB transaction marker")

    def test_failure_before_any_marker_table_is_still_a_rejection(self) -> None:
        """Report an early terminal failure even when no publication table exists yet."""
        self.db = self.work / "fresh.duckdb"
        self.viewer = Watermark(self.work, self.db)
        self.source.write_text("reading_id,site,temperature\nbad,west,invalid\n")
        with self.assertRaises(ValueError) as result:
            run_delivery(self.db, self.source, EXAMPLE, self.contract)
        self.assert_status(
            getattr(result.exception, "pipeline_run"),
            "not_committed",
            "Delivery failed without a committed publication marker",
        )
