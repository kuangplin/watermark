"""Check the authoring layout produced by product registration."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cli import register


class ChecksDirectoryTests(unittest.TestCase):
    """A new product exposes a place for optional rules at every layer."""

    def test_create_checks_directories(self) -> None:
        """All three directories survive a checkout before the first custom rule exists."""
        contract = Path(__file__).resolve().parents[1] / "demo/store_returns/contracts/store_returns/contract.yaml"
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            register(root, "store_returns", contract)
            for layer in ("raw", "trusted", "refined"):
                checks = root / "pipelines" / layer / "store_returns" / "checks"
                self.assertTrue((checks / ".gitkeep").is_file(), str(checks))
                self.assertEqual(list(checks.glob("*.sql")), [])

    def test_layer_map_tracks_files_and_preserves_notes(self) -> None:
        """Refresh the linked file index after a custom check is added without losing hand-written notes."""
        from shutil import copytree

        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "product"
            copytree(Path(__file__).resolve().parents[1] / "demo/store_returns", root)
            contract = root / "contracts/store_returns/contract.yaml"
            register(root, "store_returns", contract)
            layer = root / "pipelines/refined/store_returns"
            guide = layer / "README.md"
            self.assertTrue(guide.is_file())
            guide.write_text("Owner note.\n\n" + guide.read_text())
            register(root, "store_returns", contract)
            self.assertTrue(guide.read_text().startswith("Owner note."))
            for file in layer.rglob("*"):
                if file.is_file() and file.name != "README.md" and "__pycache__" not in file.parts:
                    self.assertIn(f"]({file.relative_to(layer)})", guide.read_text())
