"""Exercise documentation diagnostics against small, isolated Python sources."""

import tempfile
import unittest
from pathlib import Path


class CodeDocsTests(unittest.TestCase):
    """Check each documentation boundary using the same repository-relative path."""

    def test_missing_and_placeholder_docs_report_the_definition(self) -> None:
        """Require exact source locations for missing and placeholder descriptions, including descriptive test methods."""
        from harness.code_docs import check_python_docs

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "test_delivery.py")
            path.write_text(
                'class Delivery:\n    """TODO"""\n'
                "    def _capture(self):\n        pass\n"
                "    def test_delivery_preserves_input(self):\n        pass\n"
                "    def test_it(self):\n        pass\n"
            )
            issues = check_python_docs(Path(tmp), [path.name])
            self.assertEqual([issue["line"] for issue in issues], [1, 1, 3, 5, 7])
            self.assertTrue(all(issue["path"] == path.name for issue in issues))

    def test_documented_async_and_nested_definitions_pass(self) -> None:
        """Accept a documented coroutine and its local helper without executing the module."""
        from harness.code_docs import check_python_docs

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "reader.py")
            path.write_text(
                '"""Capture immutable deliveries for replay."""\n'
                'async def capture():\n    """Read the submitted bytes once."""\n'
                '    def flush():\n        """Persist any pending bytes."""\n'
            )
            self.assertEqual(check_python_docs(Path(tmp), [path]), [])
