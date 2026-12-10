"""Check the repository formatter against freshly generated pipeline metadata."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from harness.metadata import parse_yaml
from tests.product_fixture import write_product


ROOT = Path(__file__).resolve().parents[1]


class AssetStyleTests(unittest.TestCase):
    """Protect the build-to-commit path for generated contracts and layer files."""

    def test_generated_product_yaml_including_long_strings_is_already_formatted(self) -> None:
        """Ensure the generated YAML retains a long contract intent without formatter edits."""
        contract = parse_yaml((ROOT / "demo/equipment/contracts/equipment/contract.yaml").read_text())
        contract["intent"] = "Keep one site total per delivery. " * 12 + "Preserve the original units."
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_product(root, contract)
            paths = [path.relative_to(root) for path in root.rglob("*.yaml")]
            result = subprocess.run(
                [ROOT / "scripts/format-assets", "--", *paths], cwd=root, capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
