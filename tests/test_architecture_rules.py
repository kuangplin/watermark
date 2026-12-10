"""Exercise dependency directions for shared rules, adapters and product entry points."""

from __future__ import annotations

import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class ArchitectureTests(unittest.TestCase):
    """Check the same static diagnostics that protect a staged file tree."""

    def check(self, name: str, source: typing.Any) -> typing.Any:
        """Write one source file in an isolated checkout and inspect its imports."""
        from harness.architecture_rules import check_architecture

        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = Path(name)
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(source)
            return check_architecture(root, [path])

    def test_prohibited_edges(self) -> None:
        """Reject engine and driver leaks through absolute, relative and nested imports."""
        for path, statement in [
            ("pipelines/common/new_rule.py", "import duckdb as db"),
            ("pipelines/common/new_rule.py", "from . import product_runtime"),
            ("harness/contracts.py", "from adapters import csv_file"),
            ("harness/metadata.py", "from demo.equipment import setup"),
            ("adapters/csv_file.py", "from watermark_console.server import serve"),
            ("adapters/csv_file.py", "from controller import runner"),
            ("harness/code_docs.py", "from airflow.sdk import DAG"),
            ("demo/equipment/pipelines/raw/equipment/dag.py", "import duckdb"),
            ("pipelines/common/product_runtime.py", "from watermark_console import inputs"),
        ]:
            with self.subTest(path=path, statement=statement):
                issues = self.check(path, "def run():\n    " + statement + "\n")
                self.assertEqual([(i["code"], i["line"]) for i in issues], [("ARCH_IMPORT", 2)])

    def test_inward_dependencies(self) -> None:
        """Permit source adapters to share domain logic and product DAGs to use the scheduler."""
        for path, statement in [
            ("adapters/csv_file.py", "from pipelines.common.records import typed_row"),
            ("adapters/sqlite_snapshot.py", "import sqlite3"),
            ("harness/contracts.py", "from .metadata import parse_yaml"),
            ("pipelines/common/product_runtime.py", "from adapters.duckdb_analytics import connect"),
            ("demo/sample/pipelines/raw/sample/dag.py", "from pipelines.common.product_dags import make_dag"),
        ]:
            with self.subTest(path=path):
                self.assertEqual(self.check(path, statement), [])

    def test_input_rules_live_inward(self) -> None:
        """Preserve the adapter compatibility API and keep the shared rules independent."""
        from adapters import records as legacy
        from pipelines.common import records

        self.assertIs(legacy.InputError, records.InputError)
        self.assertIs(legacy.typed_row, records.typed_row)
        self.assertEqual(records.typed_row({"n": "1"}, {"n": "BIGINT"}, 1), (1,))
