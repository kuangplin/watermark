"""Exercise YAML authoring and file discovery at the pipeline metadata boundary."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from harness.metadata import equivalent, parse_yaml, resolve_file, yaml_text


class MetadataTests(unittest.TestCase):
    """Check strict decoding, field order and metadata-file resolution."""

    def test_preserve_column_order_and_types_on_round_trip(self) -> None:
        """Round-trip declared column order and distinguish booleans from integers."""
        columns = {"site": "north", "observed": "2026-12-09", "count": 2, "live": False}
        decoded = parse_yaml(yaml_text(columns))
        self.assertEqual(list(decoded.items()), list(columns.items()))
        self.assertFalse(equivalent(1, True))

    def test_duplicate_alias_and_extra_document_are_rejected(self) -> None:
        """Reject duplicate YAML keys, aliases and a second document in the same file."""
        for text in ("fields: {a: 1, a: 2}", "a: &x 1\nb: *x", "a: 1\n---\nb: 2"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_yaml(text)

    def test_choose_only_one_metadata_definition(self) -> None:
        """Resolve a single metadata extension and reject competing files for one definition."""
        with TemporaryDirectory() as tmp:
            stem = Path(tmp) / "contract"
            self.assertEqual(resolve_file(stem), stem.with_suffix(".yaml"))
            for suffix in (".yml", ".json"):
                alternate = stem.with_suffix(suffix)
                alternate.touch()
                self.assertEqual(resolve_file(stem), alternate)
                stem.with_suffix(".yaml").touch()
                with self.assertRaisesRegex(ValueError, "Multiple"):
                    resolve_file(stem)
                alternate.unlink()
                stem.with_suffix(".yaml").unlink()
