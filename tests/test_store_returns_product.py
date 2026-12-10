"""Exercise the real store writer and the analyst-facing SQL together."""

from __future__ import annotations

import sqlite3
import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

DEMO = Path(__file__).resolve().parents[1] / "demo/store_returns"


class StoreReturnsProductTest(unittest.TestCase):
    """Verify analyst-visible results after source edits and rollback."""

    def test_two_edits_and_rollback(self) -> None:
        """Capture two committed source revisions while omitting a rolled-back edit from the change feed."""
        self.assertTrue((DEMO / "source.sql").is_file(), "missing store writer schema")
        with TemporaryDirectory() as temp, sqlite3.connect(Path(temp) / "store.sqlite") as db:
            db.executescript((DEMO / "source.sql").read_text())
            db.execute("INSERT INTO return_headers VALUES ('A', 101)")
            db.execute("INSERT INTO return_lines VALUES ('A',101,1,'kettle',1,1,100)")
            db.commit()
            db.execute("UPDATE return_lines SET quantity=99, revision=9")
            db.rollback()
            self.assertEqual(db.execute("SELECT quantity FROM return_lines").fetchall(), [(1,)])
            for rev, qty in [(2, 3), (3, 0)]:
                db.execute("UPDATE return_lines SET revision=?, quantity=?", (rev, qty))
            db.commit()
            self.assertEqual(
                db.execute("SELECT revision, quantity FROM return_changes ORDER BY change_id").fetchall(),
                [(1, 1), (2, 3), (3, 0)],
            )
            for statement in (
                "DELETE FROM return_lines",
                "UPDATE return_lines SET line_no=2",
                "UPDATE return_changes SET quantity=99",
                "DELETE FROM return_changes",
            ):
                with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                    db.execute(statement)

    def test_current_lines_remain_valid_for_bootstrap_after_late_replay(self) -> None:
        """Rebuild from current return lines after an older event is replayed."""
        from demo.store_returns.seed import seed

        with TemporaryDirectory() as temp:
            source = Path(temp) / "returns.sqlite"
            seed(source)
            with sqlite3.connect(source) as db:
                key = "WHERE store='Downtown' AND return_id=101 AND line_no=1"
                db.execute(f"UPDATE return_lines SET quantity=0,revision=2 {key}")
                db.execute(f"UPDATE return_lines SET quantity=1,revision=1 {key}")
                self.assertEqual(db.execute(f"SELECT quantity,revision FROM return_lines {key}").fetchone(), (0, 2))
                recent = db.execute("SELECT quantity,revision FROM return_changes ORDER BY change_id DESC LIMIT 2")
                self.assertEqual(recent.fetchall(), [(1, 1), (0, 2)])
                db.execute("UPDATE return_feed_state SET retention_floor=4")
                self.assertEqual(db.execute("SELECT MIN(change_id) FROM return_changes").fetchone(), (5,))
            seed(source)
            with sqlite3.connect(source) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM return_changes").fetchone(), (2,))

    def test_report_after_omission_cancellation_and_replay(self) -> None:
        """Compute the published returns report after omitted, canceled and redelivered lines."""
        self.assertTrue(
            (DEMO / "pipelines/trusted/store_returns/transform.sql").is_file(), "missing trusted returns model"
        )
        with duckdb.connect() as db:

            def sql(stage: str, filename: typing.Any) -> str:
                """Read a named SQL artifact from the store returns product."""
                return (DEMO / f"pipelines/{stage}/store_returns/{filename}.sql").read_text()

            db.execute(sql("raw", "ddl"))
            db.execute("""INSERT INTO raw_store_returns VALUES
                ('Downtown',101,1,'kettle',1,1,100), ('Downtown',101,2,'toaster',1,1,100),
                ('Downtown',101,1,'kettle',2,2,50), ('Downtown',101,1,'kettle',3,2,51),
                ('Downtown',101,1,'kettle',2,2,50), ('Downtown',101,1,'kettle',3,2,51),
                ('Downtown',102,1,'kettle',1,1,100), ('Uptown',101,1,'kettle',1,1,100)""")
            db.execute("CREATE VIEW trusted_store_returns AS " + sql("trusted", "transform"))

            def report() -> typing.Any:
                """Fetch sorted rows produced by the actual refined transform."""
                return sorted(db.execute(sql("refined", "transform")).fetchall())

            self.assertEqual(report(), [("Downtown", "kettle", 4), ("Downtown", "toaster", 1), ("Uptown", "kettle", 1)])
            db.execute("""INSERT INTO raw_store_returns VALUES
                ('Downtown',101,2,'toaster',0,2,200), ('Downtown',101,2,'toaster',1,1,100)""")
            self.assertEqual(report(), [("Downtown", "kettle", 4), ("Downtown", "toaster", 0), ("Uptown", "kettle", 1)])
