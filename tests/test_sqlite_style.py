"""Check canonical formatting against executable SQLite source definitions."""

import sqlite3
import unittest
from pathlib import Path


class SqliteStyleTests(unittest.TestCase):
    """Verify dialect dispatch and formatting against a live SQLite connection."""

    def test_format_source_preserves_trigger_behavior_and_is_idempotent(self) -> None:
        """A formatted source must still enforce its identity and capture rules."""
        from harness.sqlite_style import format_sqlite

        path = Path(__file__).resolve().parents[1] / "demo/store_returns/source.sql"
        sql = path.read_text()
        dirty = sql.replace("PRAGMA", "pragma", 1)
        formatted = format_sqlite(dirty)
        self.assertNotEqual(formatted, dirty)
        self.assertEqual(format_sqlite(formatted), formatted)
        self.assertEqual(formatted, sql)
        with sqlite3.connect(":memory:") as db:
            db.executescript(formatted)
            db.execute("INSERT INTO return_headers VALUES ('A', 1)")
            db.execute("INSERT INTO return_lines VALUES ('A', 1, 1, 'pen', 4, 1, 10)")
            self.assertEqual(db.execute("SELECT quantity FROM return_changes").fetchone(), (4,))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "identity is immutable"):
                db.execute("UPDATE return_lines SET line_no = 2")

    def test_source_naming_and_format_diagnostics(self) -> None:
        """Source paths select SQLite and diagnostics identify the first changed line."""
        from harness.sqlite_style import is_sqlite_source, sqlite_format_issues

        self.assertTrue(is_sqlite_source("demo/new/source.sql"))
        self.assertTrue(is_sqlite_source("schema/new.sqlite.sql"))
        self.assertFalse(is_sqlite_source("pipelines/raw/returns/transform.sql"))
        (issue,) = sqlite_format_issues(
            "source.sql", "-- Count return headers.\nselect count(*) from return_headers;\n"
        )
        self.assertEqual((issue["path"], issue["code"], issue["line"]), ("source.sql", "FORMAT", 2))
