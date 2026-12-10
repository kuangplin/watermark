"""Verify repository diagnostics on the exact files selected for a style check."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.repository_style import python_format


class RepositoryStyleTests(unittest.TestCase):
    """Exercise deterministic check and write modes against an unformatted file."""

    def test_check_preserves_bytes_and_fix_is_idempotent(self) -> None:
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

    def test_type_check_rejects_wrong_types_in_nested_files(self) -> None:
        """Fail on bad types in both runtime and test files; accept the corrected files."""
        from harness.repository_style import type_check

        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = Path(__file__).resolve().parents[1] / "mypy.ini"
            (root / "mypy.ini").write_bytes(config.read_bytes())
            paths = [Path("demo/nested.py"), Path("tests/test_nested.py")]
            for path in paths:
                (root / path.parent).mkdir()
                (root / path).write_text(
                    'def answer() -> int:\n    return "wrong"\ndef missing(value):\n    return value\n'
                )
            diagnostics = type_check(root, paths)
            self.assertEqual(len(diagnostics), 1, diagnostics)
            message = diagnostics[0]["message"]
            self.assertIn("[no-untyped-def]", message)
            for path in paths:
                self.assertIn(f"{path}:2:", message)
                (root / path).write_text("def answer() -> int:\n    return 1\n")
            self.assertEqual(type_check(root, paths), [])

    def test_readme_map_catches_missing_and_stale_entries(self) -> None:
        """Require linked purposes for current files and reject deleted file entries."""
        from harness.readme_maps import check_maps

        with TemporaryDirectory() as directory:
            root = Path(directory)
            readme = Path("README.md")
            (root / readme).write_text("# Guide\n\n## Directory map\n\n| [old.py](old.py) | Old behavior. |\n")
            codes = {item["code"] for item in check_maps(root, [readme, Path("new.py")])}
            self.assertEqual(codes, {"README_MISSING_ENTRY", "README_STALE_ENTRY"})
