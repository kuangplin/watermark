"""Read-only source previews stay bounded and limited to explicit inputs."""

from pathlib import Path
import sqlite3
import tempfile
import unittest

from watermark_console.server import Watermark


class SourceInspectorTests(unittest.TestCase):
    """Verify preview bounds for explicitly registered files and tables."""

    def setUp(self) -> None:
        """Seed CSV and SQLite inputs with oversized text and blob values."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.csv = self.root / "source.csv"
        self.csv.write_text('a,b\n1,"hello, world"\n')
        self.db = self.root / "source.sqlite"
        with sqlite3.connect(self.db) as con:
            con.execute("CREATE TABLE items (name TEXT, value BLOB)")
            con.executemany("INSERT INTO items VALUES (?, zeroblob(10000))", [("x" * 2000,)] * 42)
            con.execute("CREATE VIEW hidden AS SELECT * FROM items")
        self.viewer = Watermark(self.root, self.root / "warehouse.duckdb", sources=[self.csv, self.db])

    def test_sqlite_and_csv_previews_are_bounded_and_read_only(self) -> None:
        """Limit preview rows and cell size without mutating registered CSV or SQLite sources."""
        csv = self.viewer.inputs("file:source.csv", "")
        self.assertEqual(csv["rows"], [["1", "hello, world"]])
        db = self.viewer.inputs("file:source.sqlite", "")
        self.assertEqual(db["tables"], ["items"])
        self.assertEqual(len(db["rows"]), 40)
        self.assertTrue(db["more"])
        self.assertLess(len(db["rows"][0][0]), 1000)
        self.assertEqual(db["rows"][0][1], "[10000 bytes]")
        self.db.unlink()
        unavailable = self.viewer.inputs("file:source.sqlite", "")
        self.assertIn("unavailable", unavailable["message"].lower())
        self.assertFalse(self.db.exists())
        self.assertEqual(len(unavailable["sources"]), 2)

    def test_arbitrary_path_and_unregistered_table_are_rejected(self) -> None:
        """Restrict SQLite inspection to approved files and exposed tables."""
        with self.assertRaises(ValueError):
            self.viewer.inputs(str(self.csv), "")
        with self.assertRaises(ValueError):
            self.viewer.inputs("file:source.sqlite", "hidden")

    def test_missing_referenced_product_still_offers_available_sources(self) -> None:
        """List independently registered files when the referenced product cannot be loaded."""
        result = self.viewer.inputs("product:removed", "")
        self.assertIn("no longer active", result["message"])
        self.assertEqual(result["sources"][0][0], "file:source.csv")
