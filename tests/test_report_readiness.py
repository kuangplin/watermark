"""Prove what an on-time report means using real scheduled stages and disposable sources."""

import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from adapters.duckdb_analytics import connect
from demo.store_returns.setup import bootstrap
from pipelines.common import incremental, release, sla_monitor


class ReadinessTests(unittest.TestCase):
    """Exercise the boundary between a captured change and an analyst-visible result."""

    def setUp(self) -> None:
        """Give each scenario an isolated source, warehouse and schedule."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.source = self.data / "sources/store_returns.sqlite"
        _, self.warehouse = release.product_paths(self.data)
        self.end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    def test_ingest_rejects_unverified_revision_before_writing(self) -> None:
        """The wrong peak passes structural checks but fails the independent examples."""
        example = Path(shutil.copytree(release.ROOT / "demo/equipment", self.data / "example"))
        sql = example / "pipelines/refined/equipment/transform.sql"
        sql.write_text(sql.read_text().replace("MAX(temperature)", "MIN(temperature)"))
        database = self.data / "target.duckdb"
        command = [
            sys.executable,
            "cli.py",
            "--workspace",
            str(example),
            "ingest",
            "equipment",
            str(example / "input.csv"),
            str(database),
        ]
        result = subprocess.run(command, cwd=release.ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("approved deliveries", json.loads(result.stdout)["error"])
        self.assertFalse(database.exists())

    def test_ingest_keeps_verifier_fixtures_out_of_operator_journal(self) -> None:
        """A delivery log must contain only the real input, even with a custom trace location."""
        import os
        from harness.telemetry import read_events

        example = release.ROOT / "demo/equipment"
        journal = self.data / "operator.sqlite"
        result = subprocess.run(
            [
                sys.executable,
                "cli.py",
                "--workspace",
                str(example),
                "ingest",
                "equipment",
                str(example / "input.csv"),
                str(self.data / "local.duckdb"),
            ],
            cwd=release.ROOT,
            env={**os.environ, "PIPE_TRACE_DB": str(journal)},
            capture_output=True,
            text=True,
            check=True,
        )
        delivery = json.loads(result.stdout)
        self.assertEqual({event["run"] for event in read_events(journal)}, {delivery["run"]})
        self.assertEqual(len(delivery["verified_revision"]), 64)

    def raw(self, label, hours=0):
        """Run the real raw entry point with an enrolled interval."""
        return release.run_product(
            self.data, "store_returns", "raw", label, 1, interval_end=self.end - timedelta(hours=hours)
        )

    def finish(self, token, stages=("trusted", "refined")):
        """Resume only the selected stages with the original release token."""
        for stage in stages:
            release.run_product(self.data, "store_returns", stage, "watermark__" + token["delivery"], 1, token)

    def status(self):
        """Read operator evidence without polling the producer again."""
        return incremental.incremental_status(self.warehouse, "store_returns")

    def test_capture_is_distinct_from_publication_and_readback(self) -> None:
        """Out-of-order completion must not credit an unpublished interval."""
        bootstrap(self.data, release.ROOT / "demo/store_returns")
        events = []

        def poll(now):
            """Enroll elapsed deadlines and collect notifications locally."""
            sla_monitor.tick(self.data, now, publish=lambda _, key, event: events.append(event))

        poll(self.end - timedelta(hours=2))
        self.finish(self.raw("baseline", 2))
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute(
                "UPDATE return_lines SET quantity=6, revision=2 WHERE store='Downtown' AND return_id=101 AND line_no=1"
            )
        earlier = self.raw("earlier", 1)
        status = self.status()
        self.assertEqual((status["checkpoint"], status["backlog"]), (5, 0))
        self.assertEqual((status["published_checkpoint"], status["confirmed_checkpoint"]), (4, 4))
        self.assertEqual(status["report_status"], "pending")
        self.finish(earlier, ("trusted",))
        later = self.raw("later")
        self.finish(later)
        self.finish(earlier, ("refined",))
        status = self.status()
        self.assertEqual((status["published_checkpoint"], status["confirmed_checkpoint"]), (5, 5))
        self.assertEqual(status["report_status"], "confirmed")
        self.assertEqual(status["confirmed_delivery"], later["delivery"])
        self.assertEqual(status["confirmed_release"], later["release_id"])
        self.assertGreaterEqual(status["capture_to_read_seconds"], 0)
        self.finish(later)
        self.assertEqual(self.status()["confirmed_at"], status["confirmed_at"])
        with connect(self.warehouse, read_only=True) as warehouse:
            self.assertEqual(
                warehouse.execute(
                    "SELECT total_units FROM refined_store_returns WHERE store='Downtown' AND product='kettle'"
                ).fetchone(),
                (7,),
            )
        poll(self.end + timedelta(hours=1))
        rows = {r["interval_end"]: r for r in sla_monitor.status(self.data) if r["scope"] == "product"}
        self.assertEqual(rows[earlier["interval_end"]]["state"], "late")
        self.assertIsNone(rows[earlier["interval_end"]]["completed_at"])
        self.assertEqual(rows[later["interval_end"]]["completed_at"], status["confirmed_at"])

    def test_missing_partition_and_omitted_change_hold_last_good_report(self) -> None:
        """Detect a silent store and a source edit that never entered the outbox."""
        bootstrap(self.data, release.ROOT / "demo/store_returns")
        self.finish(self.raw("baseline", 2))
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("DROP TRIGGER log_return_update")
            db.execute("UPDATE return_lines SET quantity=9, revision=2 WHERE store='Uptown'")
        with self.assertRaisesRegex(ValueError, "source_reconciliation"):
            self.finish(self.raw("omission", 1))
        self.assertEqual(self.status()["report_status"], "pending")
        with connect(self.warehouse, read_only=True) as warehouse:
            self.assertEqual(
                warehouse.execute("SELECT total_units FROM refined_store_returns WHERE store='Uptown'").fetchone(), (1,)
            )
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("DROP TRIGGER cancel_explicitly")
            db.execute("DELETE FROM return_lines WHERE store='Uptown'")
        with self.assertRaisesRegex(ValueError, "required partition"):
            self.raw("missing")
        self.assertEqual(self.status()["report_status"], "source_error")

    def test_reader_denies_unauthorized_and_stale_data(self) -> None:
        """An authorized reader only gets the checked projection of the current delivery."""
        from demo.store_returns.report import read_report

        bootstrap(self.data, release.ROOT / "demo/store_returns")
        self.finish(self.raw("first", 1))
        first = read_report(self.data)
        self.assertEqual(
            first["rows"], [["Downtown", "kettle", 2], ["Downtown", "toaster", 1], ["Uptown", "kettle", 1]]
        )
        self.assertEqual(first["checkpoint"], 4)
        self.assertGreaterEqual(self.status()["oldest_change_to_read_seconds"], 0)
        with patch("demo.store_returns.report.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(hours=2)
            with self.assertRaisesRegex(ValueError, "stale"):
                read_report(self.data)
        with patch("demo.store_returns.report.visible_report") as stored:
            stored.return_value = {"run": first["run"], "release_id": first["release"], "column_pii": {"store": "pii"}}
            with self.assertRaisesRegex(ValueError, "review"):
                read_report(self.data)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute(
                "UPDATE return_lines SET quantity=6,revision=2 WHERE store='Downtown' AND return_id=101 AND line_no=1"
            )
        next_token = self.raw("next")
        with self.assertRaisesRegex(ValueError, "pending"):
            read_report(self.data)
        self.finish(next_token)
        with self.assertRaisesRegex(ValueError, "version"):
            read_report(self.data, expected_run=first["run"])
        self.assertEqual(read_report(self.data)["rows"][0][2], 7)
        with closing(sqlite3.connect(self.source)) as db, db:
            key = "WHERE store='Downtown' AND return_id=101 AND line_no=1"
            db.execute("UPDATE return_lines SET quantity=6 " + key)
            db.execute("UPDATE return_lines SET quantity=99, revision=1, updated_at=1 " + key)
        self.finish(self.raw("repeated-and-late"))
        self.assertEqual(read_report(self.data)["rows"][0][2], 7)
        with connect(self.warehouse) as warehouse:
            warehouse.execute("UPDATE refined_store_returns SET total_units=123")
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            read_report(self.data)
        with connect(self.warehouse) as warehouse:
            warehouse.execute("DELETE FROM pipeline_publications")
        self.assertEqual(self.status()["report_status"], "unavailable")
        self.assertIsNone(self.status()["confirmed_checkpoint"])

    def test_readback_failure_and_recovery(self) -> None:
        """A stale reader must not earn a product completion or republish on retry."""

        bootstrap(self.data, release.ROOT / "demo/store_returns")
        token = self.raw("delayed")
        with patch("pipelines.common.product_runtime.read_publication", side_effect=ValueError("stale dashboard")):
            with self.assertRaisesRegex(ValueError, "stale dashboard"):
                self.finish(token)
        with closing(sla_monitor.connect(self.data)) as monitor:
            completed = dict(monitor.execute("SELECT scope,at FROM commits WHERE product='store_returns'"))
        self.assertIn("refined", completed)
        self.assertNotIn("product", completed)
        self.assertIsNone(self.status()["confirmed_checkpoint"])
        self.assertEqual(self.status()["published_checkpoint"], 4)
        self.finish(token, ("refined",))
        self.assertEqual(self.status()["report_status"], "confirmed")
        with connect(self.warehouse, read_only=True) as warehouse:
            self.assertEqual(warehouse.execute("SELECT count(*) FROM pipeline_publications").fetchone(), (1,))

    def test_reader_accepts_only_a_valid_token_on_one_resource(self) -> None:
        """Check HTTP authorization, route restrictions and response caching."""
        from http.client import HTTPConnection
        from threading import Thread
        from demo.store_returns.report import server

        token = "t" * 48
        with self.assertRaises(ValueError):
            server(self.data, "", 0)
        with (
            server(self.data, token, 0) as api,
            patch("demo.store_returns.report.read_report", return_value={"rows": []}) as read,
        ):
            thread = Thread(target=api.serve_forever, daemon=True)
            thread.start()
            try:
                for path, key, expected in [
                    ("/returns", "", 401),
                    ("/returns", "wrong", 401),
                    ("/api/database", token, 404),
                    ("/returns?table=raw", token, 404),
                    ("/returns", token, 200),
                ]:
                    with closing(HTTPConnection("127.0.0.1", api.server_port, timeout=5)) as client:
                        client.request("GET", path, headers={"Authorization": "Bearer " + key})
                        result = client.getresponse()
                        self.assertEqual(result.status, expected)
                        self.assertEqual(result.getheader("Cache-Control"), "no-store")
                        result.read()
                read.assert_called_once_with(self.data)
            finally:
                api.shutdown()
                thread.join()
