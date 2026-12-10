import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness.pipeline import ROOT, reconcile_publication, run_delivery
from harness.telemetry import read_events, summaries


class DeliveryObservabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "sales.duckdb"
        self.journal = Path(tmp.name) / "trace.sqlite"
        self.fixture = ROOT / "examples/sales/csv_replay/sales.csv"
        env = patch.dict("os.environ", {"PIPE_TRACE_DB": str(self.journal)})
        env.start()
        self.addCleanup(env.stop)

    def test_replay_metrics_and_commit_marker(self):
        run_delivery(self.db, self.fixture, ROOT)
        run = run_delivery(self.db, self.fixture, ROOT)
        events = read_events(self.journal, run)
        stages = {e["stage"]: e for e in events if e["event"] == "stage_completed"}
        self.assertEqual(stages["raw"]["delivery_rows"], 3)
        self.assertEqual(stages["raw"]["total_raw_rows"], 6)
        self.assertEqual(stages["trusted"]["actual_rows"], 3)
        self.assertEqual(stages["publish"]["actual_rows"], 1)
        self.assertEqual(events[-1]["publication"], "committed")
        incomplete = summaries(events[:-2])
        reconcile_publication(self.db, incomplete)
        self.assertEqual(incomplete[0]["evidence"], "DuckDB transaction marker")

    def test_bad_amount_is_locatable_without_payload(self):
        source = self.db.parent / "delivery.csv"
        source.write_text("store_id,sale_id,business_date,amount_cents\nA,private-id,2026-12-01,unknown\n")
        with self.assertRaises(ValueError) as caught:
            run_delivery(self.db, source, ROOT)
        events = read_events(self.journal, caught.exception.pipeline_run)
        failure = summaries(events)[0]["first_failure"]
        self.assertEqual((failure["stage"], failure["field"], failure["source_row"]),
                         ("raw", "amount_cents", 2))
        self.assertNotIn("private-id", json.dumps(events))
        self.assertEqual(events[-1]["publication"], "not_committed")

    def test_kill_leaves_durable_stage_and_no_false_success(self):
        child = subprocess.run([sys.executable, "-m", "harness.acceptance", str(self.db),
                                str(self.fixture), str(ROOT)], cwd=ROOT)
        self.assertEqual(child.returncode, 73)
        runs = summaries(read_events(self.journal))
        reconcile_publication(self.db, runs)
        self.assertEqual((runs[0]["last_stage"], runs[0]["last_event"]), ("publish", "stage_started"))
        self.assertEqual(runs[0]["publication"], "unconfirmed")
        self.assertIn("No committed", runs[0]["evidence"])
