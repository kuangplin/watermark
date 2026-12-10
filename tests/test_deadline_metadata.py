"""Validate deadline and raw arrival settings through release capture."""

import unittest
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from harness.contracts import validate
from harness.metadata import parse_yaml, yaml_text
from pipelines.common.product_layout import read_files


class DeadlineMetadataTests(unittest.TestCase):
    """Exercise product, layer and source configuration with real equipment metadata."""

    def test_cron_has_a_runnable_boundary(self) -> None:
        """Reject malformed fields and expressions that can never produce an interval."""
        path = Path(__file__).resolve().parents[1] / "demo/equipment/contracts/equipment/contract.yaml"
        contract = parse_yaml(path.read_text())
        for cron in ("61 * * * *", "0 9 31 2 *"):
            with (
                self.subTest(cron=cron),
                self.assertRaisesRegex(ValueError, "schedule.cron"),
            ):
                contract["schedule"] = {"cron": cron, "timezone": "UTC"}
                validate(contract)

    def test_product_and_layer_deadlines(self) -> None:
        """Accept explicit deadlines, then reject a path that escapes the product inbox."""
        with TemporaryDirectory() as temp:
            work = Path(temp) / "product"
            copytree(Path(__file__).resolve().parents[1] / "demo/equipment", work)
            path = work / "contracts/equipment/contract.yaml"
            contract = parse_yaml(path.read_text())
            contract["sla"] = {"deadline_seconds": 900}
            validate(contract)
            path.write_text(yaml_text(contract))
            raw = work / "pipelines/raw/equipment/layer.yaml"
            layer = parse_yaml(raw.read_text())
            layer["sla"] = {"deadline_seconds": 600}
            layer["file_watch"] = {
                "pattern": "equipment-%Y%m%d.csv",
                "deadline_seconds": 300,
            }
            raw.write_text(yaml_text(layer))
            read_files(work, contract)
            layer["file_watch"]["pattern"] = "../escape.csv"
            raw.write_text(yaml_text(layer))
            with self.assertRaisesRegex(ValueError, "pattern"):
                read_files(work, contract)
