"""Outbox intervals are bound to raw commits, including interrupted pulls."""

from __future__ import annotations

import sqlite3
import tempfile
import typing
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tests.product_fixture import write_product


class IncrementalFeedTests(unittest.TestCase):
    """Check outbox interval handling across raw commits and recovery."""

    def setUp(self) -> None:
        """Create an isolated source outbox and item warehouse fixture."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.source = self.work / "sap.sqlite"
        self.database = self.work / "warehouse.duckdb"
        columns = {"item": "BIGINT"}
        self.contract = dict(
            version=2,
            intent="All items",
            cases=[dict(name="one", deliveries=[[[1]]], expected=[[1]])],
            id="items",
            source=dict(kind="sqlite", table="return_changes"),
            columns=columns,
            key=["item"],
            output=dict(columns=columns, key=["item"]),
        )
        write_product(self.work, self.contract)
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""CREATE TABLE return_feed_state(singleton INTEGER, retention_floor INTEGER);
                INSERT INTO return_feed_state VALUES (1,0);
                CREATE TABLE return_changes(change_id INTEGER PRIMARY KEY, captured_at TEXT DEFAULT CURRENT_TIMESTAMP,item INTEGER);
                CREATE TABLE return_lines(item INTEGER);
                INSERT INTO return_changes(change_id,item) VALUES(1,10),(4,40);
                INSERT INTO return_lines VALUES(10),(40);""")

    def pull(self, delivery: typing.Any) -> typing.Any:
        """Run raw incremental capture against the fixture ledger."""
        from pipelines.common.incremental import run_incremental_raw

        return run_incremental_raw(
            self.work, self.contract, self.database, delivery, "v1", self.source, feed={"batch_size": 1}
        )

    def test_commit_recovery_and_exact_retry(self) -> None:
        """Advance the checkpoint after raw commit and retain the same interval on retry."""
        from pipelines.common import incremental

        with patch.object(incremental, "_acknowledge", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.pull("a")
        receipt = self.pull("b")
        self.assertEqual((receipt["incremental"]["low"], receipt["incremental"]["high"]), (1, 4))
        self.source.unlink()
        self.assertEqual(self.pull("a")["incremental"]["high"], 1)
        with self.assertRaises(sqlite3.OperationalError):
            self.pull("c")
        status = incremental.incremental_status(self.database, "items")
        assert status is not None
        self.assertEqual((status["status"], status["checkpoint"]), ("source_error", 4))

    def test_bootstrap_empty_and_retention_gap(self) -> None:
        """Bootstrap from current rows, report an empty poll and detect a later retention gap."""
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript(
                "DELETE FROM return_changes WHERE change_id=1; UPDATE return_feed_state SET retention_floor=1;"
            )
        first = self.pull("a")
        self.assertEqual((first["incremental"]["mode"], first["delivery_rows"]), ("bootstrap", 2))
        empty = self.pull("b")
        self.assertEqual(empty["incremental"]["status"], "empty")
        self.assertEqual(self.pull("b")["committed_at"], empty["committed_at"])
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("UPDATE return_feed_state SET retention_floor=7; DELETE FROM return_changes;")
        with self.assertRaisesRegex(ValueError, "retention"):
            self.pull("c")

    def test_uncommitted_retry_uses_original_payload_and_blocks_next_pull(self) -> None:
        """Require the pending delivery to consume its original bytes before another pull can begin."""
        from adapters.duckdb_analytics import connect
        from pipelines.common import incremental

        with patch.object(incremental, "run_stage", side_effect=RuntimeError("raw failed")):
            with self.assertRaisesRegex(RuntimeError, "raw failed"):
                self.pull("a")
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("UPDATE return_changes SET item=999 WHERE change_id=1;")
        with self.assertRaisesRegex(ValueError, "Retry pending raw delivery a"):
            self.pull("b")
        first = self.pull("a")
        with connect(self.database) as con:
            self.assertEqual(con.execute("SELECT item FROM raw_items").fetchall(), [(10,)])
        self.assertEqual(first["incremental"]["backlog"], 1)
        self.assertGreaterEqual(first["incremental"]["oldest_pending_seconds"], 0)
        self.assertEqual(self.pull("b")["incremental"]["low"], 1)

    def test_concurrent_pulls_get_disjoint_ranges(self) -> None:
        """Allocate nonoverlapping source-change intervals to simultaneous raw deliveries."""
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(self.pull, ("a", "b")))
        self.assertEqual(
            sorted((r["incremental"]["low"], r["incremental"]["high"]) for r in receipts), [(0, 1), (1, 4)]
        )

    def test_collision_with_existing_raw_receipt_cannot_advance_checkpoint(self) -> None:
        """Leave the cursor untouched when a mismatched raw receipt already uses the delivery ID."""
        from pipelines.common.incremental import incremental_status
        from pipelines.common.product_runtime import run_stage

        other = self.work / "other.sqlite"
        with closing(sqlite3.connect(other)) as db:
            db.executescript("CREATE TABLE return_changes(item INTEGER); INSERT INTO return_changes VALUES (999);")
        run_stage(self.work, self.contract, self.database, "raw", "a", "v1", other)
        with self.assertRaisesRegex(ValueError, "target warehouse"):
            self.pull("a")
        status = incremental_status(self.database, "items")
        assert status is not None
        self.assertIsNone(status["checkpoint"])

    def test_full_drain_records_incoming_backlog_and_age(self) -> None:
        """Record backlog size and oldest change age before consuming the full interval."""
        from pipelines.common.incremental import run_incremental_raw

        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("UPDATE return_changes SET captured_at=datetime('now','-4 hours');")
        result = run_incremental_raw(self.work, self.contract, self.database, "missed", "v1", self.source)
        metrics = result["incremental"]
        self.assertEqual((result["delivery_rows"], metrics["backlog_before"], metrics["backlog"]), (2, 2, 0))
        self.assertGreaterEqual(metrics["oldest_pending_before_seconds"], 14399)

    def test_process_death_before_and_after_raw_commit(self) -> None:
        """Recover the same next checkpoint after process loss on either side of raw commit."""
        import json
        import subprocess
        import sys

        script = """
import json, os, sys
from pathlib import Path
from pipelines.common import incremental
work = Path(sys.argv[1])
original = incremental.run_stage
def killed_stage(*args, **kwargs):
    return original(*args, **kwargs, before_commit=lambda: os._exit(78))
if sys.argv[3] == 'before':
    incremental.run_stage = killed_stage
else:
    incremental._acknowledge = lambda *args: os._exit(78)
incremental.run_incremental_raw(work, json.loads(sys.argv[2]), work/'warehouse.duckdb',
                                'a', 'v1', work/'sap.sqlite', feed={'batch_size':1})
"""
        args = [sys.executable, "-c", script, str(self.work), json.dumps(self.contract)]
        self.assertEqual(subprocess.run([*args, "before"], check=False).returncode, 78)
        with self.assertRaisesRegex(ValueError, "Retry pending"):
            self.pull("b")
        self.assertEqual(subprocess.run([*args, "after"], check=False).returncode, 78)
        self.assertEqual(self.pull("b")["incremental"]["low"], 1)

    def test_missing_source_column_does_not_become_a_literal(self) -> None:
        """Reject a missing source column even if SQLite could interpret its name as text."""
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("ALTER TABLE return_changes RENAME COLUMN item TO other;")
        with self.assertRaisesRegex((ValueError, sqlite3.Error), "no such column"):
            self.pull("a")
