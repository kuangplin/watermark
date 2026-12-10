"""Bound the amount of SQLite blob data fetched for source previews."""

from __future__ import annotations

import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import duckdb

from watermark_console.server import Watermark


class BlobPreviewTests(unittest.TestCase):
    """Inspect fetched values at the SQLite-to-Python boundary."""

    def test_large_payloads_cross_python_boundary_as_lengths(self) -> None:
        """Inspect cursor results to confirm the viewer fetches blob lengths before building the preview."""
        with TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            database = root / "preview.duckdb"
            columns = ["select", 'source"bytes', "optional bytes", "label"]
            size = 1024 * 1024
            with duckdb.connect(str(database)) as con:
                con.execute(
                    """
                    CREATE TABLE "landed""input" AS
                    SELECT i AS "select", encode(repeat('x', ?)) AS "source""bytes",
                        CASE WHEN i = 0 THEN ''::BLOB ELSE NULL END AS "optional bytes",
                        'reading' AS label FROM range(8) AS samples(i)
                """,
                    [size],
                )
            fetchall = duckdb.DuckDBPyConnection.fetchall
            fetched = []

            def observe_fetch(cursor: typing.Any) -> typing.Any:
                """Record the values crossing the cursor boundary during preview."""
                rows = fetchall(cursor)
                if [column[0] for column in cursor.description] == columns:
                    fetched.extend(rows)
                return rows

            with patch.object(duckdb.DuckDBPyConnection, "fetchall", observe_fetch):
                page = Watermark(root, database).tables('landed"input', 0)

            self.assertEqual(page["columns"], columns)
            self.assertEqual(len(fetched), 8)
            self.assertTrue(
                all(isinstance(row[1], int) for row in fetched),
                "DuckDB must project payload lengths before fetching rows",
            )
            self.assertEqual(sorted(fetched), [(i, size, 0 if i == 0 else None, "reading") for i in range(8)])
            self.assertEqual(
                sorted(page["rows"]),
                [[i, "[1048576 bytes]", "[0 bytes]" if i == 0 else None, "reading"] for i in range(8)],
            )
            self.assertFalse(page["more"])
