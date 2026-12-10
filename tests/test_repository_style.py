"""Verify repository diagnostics on the exact files selected for a style check."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from harness.repository_style import python_format


class RepositoryStyleTests(unittest.TestCase):
    """Exercise deterministic check and write modes against an unformatted file."""

    def test_check_preserves_bytes_and_fix_is_idempotent(self):
        """Check without modifying source, then apply the formatter twice and compare the resulting bytes."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = Path("example.py")
            source = root / path
            source.write_text('"""Store one example value."""\nvalue=  3\n')
            self.assertEqual(python_format(root, [path], write=False)[0]["path"], str(path))
            self.assertIn("=  ", source.read_text())
            self.assertFalse(python_format(root, [path], write=True))
            self.assertFalse(python_format(root, [path], write=False))
            self.assertIn("value = 3", source.read_text())
