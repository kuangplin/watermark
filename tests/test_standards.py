"""Challenge repository linters with malformed and misconfigured candidate sources."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from harness.contracts import modules
from harness.standards import format_duckdb_paths, python_check, sql_check


class StandardsTests(unittest.TestCase):
    """Check diagnostic locations and isolation from candidate configuration."""

    def setUp(self) -> None:
        """Create an inventory workspace containing lintable worker SQL."""
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.contract = {"version": 2, "id": "inventory"}
        self.models = modules(self.contract)
        for name in self.models.values():
            path = self.root / name
            path.parent.mkdir(parents=True)
            path.write_text("-- Publish a typed quantity.\nSELECT CAST(1 AS BIGINT) AS quantity\n")

    def test_clean_duckdb_query_and_unrelated_sql_is_out_of_scope(self) -> None:
        """Accept the declared DuckDB models while ignoring unrelated SQL outside the agreement."""
        (self.root / "scratch.sql").write_text("not a query")
        self.assertEqual(sql_check(self.root, self.contract), [])

    def test_worker_sql_requires_documentation_and_multiline_projection(self) -> None:
        """Require a purpose comment and SQLFluff's multiline projection layout for worker models."""
        path = self.models["trusted_inventory"]
        (self.root / path).write_text("SELECT id, quantity FROM incoming_inventory\n")
        codes = {issue["code"] for issue in sql_check(self.root, self.contract) if issue["path"] == path}
        self.assertIn("SQL_DOC", codes)
        self.assertIn("LT09", codes)

    def test_fix_preserves_the_authored_purpose_and_is_idempotent(self) -> None:
        """Preserve the purpose comment across formatting and leave a second pass byte-identical."""
        name = self.models["trusted_inventory"]
        path = self.root / name
        purpose = "-- Keep active inventory records.\n"
        path.write_text(purpose + "select id, quantity from incoming_inventory where active\n")
        self.assertEqual(format_duckdb_paths(self.root, [name]), [])
        expected = purpose + "SELECT\n    id,\n    quantity\nFROM incoming_inventory\nWHERE active\n"
        self.assertEqual(path.read_text(), expected)
        self.assertEqual(format_duckdb_paths(self.root, [name]), [])
        self.assertEqual(path.read_text(), expected)

    def test_file_and_inline_ignore_cannot_hide_keyword_violation(self) -> None:
        """Report the exact keyword violation even when product-local ignore directives request suppression."""
        name = self.models["trusted_inventory"]
        (self.root / ".sqlfluff").write_text("[sqlfluff]\nexclude_rules = CP01\n")
        (self.root / ".sqlfluffignore").write_text("**/*.sql\n")
        (self.root / name).write_text("-- calculate quantity\nselect 1 AS quantity -- noqa: CP01\n")
        self.assertEqual(
            sql_check(self.root, self.contract),
            [
                {
                    "tool": "sqlfluff",
                    "path": name,
                    "line": 2,
                    "column": 1,
                    "code": "CP01",
                    "message": "Keywords must be upper case.",
                }
            ],
        )

    def test_placeholder_sql_comment_does_not_document_a_rule(self) -> None:
        """Reject empty, placeholder and suppression-only comments in place of a SQL purpose statement."""
        from harness.standards import sql_documentation_issue

        for header in ("-- TODO: describe later", "-- TODO", "-- noqa: CP01", "-- ...", "--"):
            with self.subTest(header=header):
                self.assertIsNotNone(sql_documentation_issue("checks.sql", header + "\nSELECT 1;"))

    def test_inline_config_fails_before_linting(self) -> None:
        """Report a forbidden in-file SQLFluff configuration before invoking the linter."""
        name = self.models["refined_inventory"]
        (self.root / name).write_text("-- sqlfluff:rules:AL02\nselect 1\n")
        (result,) = sql_check(self.root, self.contract)
        self.assertEqual((result["code"], result["path"], result["line"]), ("INLINE_CONFIG", name, 1))

    def test_missing_model_and_parse_error_have_distinct_diagnostics(self) -> None:
        """Distinguish an absent model file from invalid SQL syntax in a present model."""
        missing = self.models["trusted_inventory"]
        (self.root / missing).unlink()
        bad = self.models["refined_inventory"]
        (self.root / bad).write_text("SELECT )\n")
        diagnostics = sql_check(self.root, self.contract)
        self.assertIn((missing, "MODEL_FILE"), [(d["path"], d["code"]) for d in diagnostics])
        self.assertIn((bad, "PRS"), [(d["path"], d["code"]) for d in diagnostics])

    def test_ruff_reports_only_source_issues_even_with_local_config(self) -> None:
        """Use the fixed Ruff profile and report the repository-relative unused import location."""
        path = self.root / "main.py"
        path.write_text("print(1)\n")
        self.assertEqual(python_check(self.root), [])
        path.write_text("import os  # noqa: F401\n")
        (self.root / "ruff.toml").write_text('exclude = ["*.py"]\n')
        (self.root / ".gitignore").write_text("*.py\n")
        (result,) = python_check(self.root)
        self.assertEqual(
            (result["tool"], result["path"], result["code"], result["line"], result["column"]),
            ("ruff", "main.py", "F401", 1, 8),
        )

    def test_a_failed_linter_is_an_infrastructure_error(self) -> None:
        """Surface a linter process failure separately from violations in candidate SQL."""
        failure = subprocess.CompletedProcess([], 1, "", "linter unavailable")
        with patch("harness.standards.subprocess.run", return_value=failure):
            with self.assertRaisesRegex(RuntimeError, "linter unavailable"):
                sql_check(self.root, self.contract)

    def test_a_partial_report_cannot_pass(self) -> None:
        """Require the SQL linter to account for every submitted model."""
        partial = subprocess.CompletedProcess([], 0, "[]", "")
        with patch("harness.standards.subprocess.run", return_value=partial):
            with self.assertRaisesRegex(RuntimeError, "every supplied model"):
                sql_check(self.root, self.contract)
