import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from harness.contracts import modules
from harness.standards import python_check, sql_check


class StandardsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.contract = {"version": 2, "id": "inventory"}
        self.models = modules(self.contract)
        for name in self.models.values():
            path = self.root / name
            path.parent.mkdir(parents=True)
            path.write_text("SELECT CAST(1 AS BIGINT) AS quantity\n")

    def test_clean_duckdb_query_and_unrelated_sql_is_out_of_scope(self):
        (self.root / "scratch.sql").write_text("not a query")
        self.assertEqual(sql_check(self.root, self.contract), [])

    def test_file_and_inline_ignore_cannot_hide_keyword_violation(self):
        name = self.models["trusted_inventory"]
        (self.root / ".sqlfluff").write_text("[sqlfluff]\nexclude_rules = CP01\n")
        (self.root / ".sqlfluffignore").write_text("**/*.sql\n")
        (self.root / name).write_text("-- calculate quantity\nselect 1 AS quantity -- noqa: CP01\n")
        self.assertEqual(sql_check(self.root, self.contract), [
            {"tool": "sqlfluff", "path": name, "line": 2, "column": 1, "code": "CP01",
             "message": "Keywords must be upper case."}])

    def test_inline_config_fails_before_linting(self):
        name = self.models["refined_inventory"]
        (self.root / name).write_text("-- sqlfluff:rules:AL02\nselect 1\n")
        result, = sql_check(self.root, self.contract)
        self.assertEqual((result["code"], result["path"], result["line"]),
                         ("INLINE_CONFIG", name, 1))

    def test_missing_model_and_parse_error_have_distinct_diagnostics(self):
        missing = self.models["trusted_inventory"]
        (self.root / missing).unlink()
        bad = self.models["refined_inventory"]
        (self.root / bad).write_text("SELECT )\n")
        diagnostics = sql_check(self.root, self.contract)
        self.assertIn((missing, "MODEL_FILE"), [(d["path"], d["code"]) for d in diagnostics])
        self.assertIn((bad, "PRS"), [(d["path"], d["code"]) for d in diagnostics])

    def test_ruff_reports_only_source_issues_even_with_local_config(self):
        path = self.root / "main.py"
        path.write_text("print(1)\n")
        self.assertEqual(python_check(self.root), [])
        path.write_text("import os  # noqa: F401\n")
        (self.root / "ruff.toml").write_text('exclude = ["*.py"]\n')
        (self.root / ".gitignore").write_text("*.py\n")
        result, = python_check(self.root)
        self.assertEqual((result["tool"], result["path"], result["code"], result["line"],
                          result["column"]), ("ruff", "main.py", "F401", 1, 8))

    def test_a_failed_linter_is_an_infrastructure_error(self):
        failure = subprocess.CompletedProcess([], 1, "", "linter unavailable")
        with patch("harness.standards.subprocess.run", return_value=failure):
            with self.assertRaisesRegex(RuntimeError, "linter unavailable"):
                sql_check(self.root, self.contract)

    def test_a_partial_report_cannot_pass(self):
        partial = subprocess.CompletedProcess([], 0, "[]", "")
        with patch("harness.standards.subprocess.run", return_value=partial):
            with self.assertRaisesRegex(RuntimeError, "every supplied model"):
                sql_check(self.root, self.contract)
