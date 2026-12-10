"""Release packages retain exactly the quality specifications proved by the verifier."""

from __future__ import annotations

import copy
import json
import typing
import unittest
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from harness.metadata import parse_yaml, yaml_text
from pipelines.common.release import (
    ROOT,
    bound_release,
    capture,
    materialize,
    publish,
    run_product,
)


class QualityReleaseTests(unittest.TestCase):
    """Check that release contents retain the verified layer checks."""

    def setUp(self) -> None:
        """Add a raw marker-rejection query to an equipment authoring workspace."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.example = self.root / "authoring"
        copytree(ROOT / "demo/equipment", self.example)
        self.layer = "pipelines/raw/equipment/layer.yaml"
        self.check = "pipelines/raw/equipment/checks/reject_marker.sql"
        self.query = "-- Reject readings with the configured marker.\nSELECT *\nFROM raw_equipment\nWHERE reading_id = 'invalid_marker';\n"
        path = self.example / self.check
        path.parent.mkdir(exist_ok=True)
        path.write_text(self.query)
        layer = self.example / self.layer
        settings = parse_yaml(layer.read_text())
        settings.setdefault("custom_checks", []).append({"name": "reject_marker", "sql": "checks/reject_marker.sql"})
        layer.write_text(yaml_text(settings))
        self.data = self.root / "data"

    def capture(self) -> typing.Any:
        """Package the fixture's approved equipment definitions and input."""
        return capture(self.example / "contracts/equipment/contract.yaml", self.example, self.example / "input.csv")

    def test_invalid_packages_and_linked_destinations_leave_no_partial_release(self) -> None:
        """Reject malformed bundles and linked destinations without leaving partial release artifacts."""
        bundle = json.loads(self.capture()[0])
        for mutation in ("missing", "extra", "traversal", "weaken factory check"):
            with self.subTest(mutation=mutation):
                package = copy.deepcopy(bundle)
                files = package["files"]
                if mutation == "missing":
                    del files[self.check]
                elif mutation == "extra":
                    files[self.check + ".bak"] = self.query
                elif mutation == "traversal":
                    files[self.layer] = files[self.layer].replace("checks/reject_marker.sql", "checks/../escape.sql")
                else:
                    files["pipelines/raw/equipment/checks.sql"] = "SELECT 1 WHERE FALSE"
                target = self.root / "candidate"
                with self.assertRaises(ValueError):
                    materialize(target, package)
                self.assertFalse(target.exists())
        target = self.root / "linked"
        folder = target / Path(self.check).parent.parent
        folder.mkdir(parents=True)
        (folder / "checks").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            materialize(target, bundle)
        self.assertFalse((target / "contracts").exists())
        self.assertFalse((self.root / "reject_marker.sql").exists())

    def test_verification_uses_custom_sql_and_retries_use_bound_bytes(self) -> None:
        """Retain a delivery's verified custom check bytes when a newer release is promoted."""
        check = self.example / self.check
        check.write_text(
            "-- Reject readings with the configured marker.\nSELECT *\nFROM raw_equipment\nWHERE reading_id = 'r1';"
        )
        with self.assertRaisesRegex(ValueError, "reject_marker"):
            publish(self.data, "equipment_raw", *self.capture())
        check.write_text(self.query)
        (self.example / "input.csv").write_text("reading_id,site,temperature\ninvalid_marker,north,10\n")
        old = publish(self.data, "equipment_raw", *self.capture())
        with self.assertRaisesRegex(ValueError, "reject_marker"):
            run_product(self.data, "equipment", "raw", "bad-delivery", 1)
        check.write_text(
            "-- Reject readings with the configured marker.\nSELECT *\nFROM raw_equipment\nWHERE reading_id = 'different_marker';"
        )
        new = publish(self.data, "equipment_raw", *self.capture())
        self.assertNotEqual(old, new)
        pinned, release_id, _ = bound_release(self.data, "equipment_raw", "bad-delivery", 2)
        self.assertEqual((release_id, pinned["files"][self.check]), (old, self.query))
        with self.assertRaisesRegex(ValueError, "reject_marker"):
            run_product(self.data, "equipment", "raw", "bad-delivery", 2)
        self.assertEqual(run_product(self.data, "equipment", "raw", "new-delivery", 1)["release_id"], new)
