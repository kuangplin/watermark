"""Verified Airflow packages pin each downstream attempt to its original raw delivery."""

import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

import duckdb

from harness.telemetry import journal_for, read_events, summaries
from demo.equipment.setup import bootstrap, prepare
from pipelines.common.release import current_releases
from pipelines.common.release import ROOT, capture, digest, materialize, product_paths, publish, run_product


class ProductScheduleTests(unittest.TestCase):
    """Follow one delivery through independent scheduled layer runs."""

    def setUp(self) -> None:
        """Copy the equipment product into an isolated scheduling workspace."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.example = self.root / "example"
        copytree(ROOT / "demo/equipment", self.example)
        self.data = self.root / "data"

    def test_raw_retry_override_is_installed_from_verified_metadata(self) -> None:
        """Restore the packaged raw retry policy even after an author edits the workspace."""
        from unittest.mock import Mock, patch
        from pipelines.common.release import install_product_dags

        layer = self.example / "pipelines/raw/equipment/layer.yaml"
        original = layer.read_text()
        layer.write_text(original + "retry:\n  count: 0\n  delay_seconds: 30\n  exponential_backoff: true\n")
        manifest = json.loads(self.capture()[0])
        layer.write_text(original)
        install_product_dags(self.data, manifest)
        factory = Mock()
        with patch.dict("sys.modules", {"pipelines.common.product_dags": factory}):
            for stage in ("raw", "trusted"):
                exec((self.data / "airflow-dags" / f"equipment_{stage}.py").read_text(), {})
                expected = {"count": 0, "delay_seconds": 30, "exponential_backoff": True}
                self.assertEqual(factory.make_dag.call_args.kwargs, {"retry": expected} if stage == "raw" else {})

    def capture(self):
        """Capture the equipment release from the fixture workspace."""
        return capture(self.example / "contracts/equipment/contract.yaml", self.example, self.example / "input.csv")

    def test_product_bundle_rejects_an_untrusted_dag_and_preserves_yaml_comments(self) -> None:
        """Reject a modified DAG before promotion and retain annotations in the approved YAML."""
        layer = self.example / "pipelines/raw/equipment/layer.yaml"
        layer.write_text("# midnight schedule\n" + layer.read_text())
        package, source = self.capture()
        package = json.loads(package)
        temp = self.root / "materialized"
        materialize(temp, package)
        self.assertEqual((temp / layer.relative_to(self.example)).read_text(), layer.read_text())
        dag = "pipelines/raw/equipment/dag.py"
        package["files"][dag] += "raise RuntimeError('unverified DAG')\n"
        with self.assertRaisesRegex(ValueError, "differs from approved contract"):
            publish(self.data, "equipment_raw", json.dumps(package).encode(), source)
        self.assertFalse((self.data / "airflow-dags").exists())

    def test_promote_between_stages_restart_and_retry(self) -> None:
        """Carry the original delivery's binding through a promotion, scheduler restart and retry."""
        original = prepare(self.data, self.example)
        token = run_product(self.data, "equipment", "raw", "scheduled-A", 1)
        triggered = "watermark__" + token["delivery"]
        (self.example / "input.csv").write_text("reading_id,site,temperature\nad1,east,40\n")
        updated = publish(self.data, "equipment_raw", *self.capture())
        self.assertNotEqual(updated, original)
        (self.data / "airflow-dags/equipment_trusted.py").unlink()
        # A restart restores the durable active version even with a changed example on disk.
        (self.example / "input.csv").write_text("bogus")
        bootstrap(self.data, self.example)
        self.assertTrue((self.data / "airflow-dags/equipment_trusted.py").is_file())
        self.assertEqual(
            current_releases(self.data)["equipment_raw"]["input_sha256"],
            digest(b"reading_id,site,temperature\nad1,east,40\n"),
        )
        with self.assertRaisesRegex(ValueError, "upstream delivery binding"):
            run_product(self.data, "equipment", "trusted", triggered, 1, {**token, "release_id": updated})
        for stage in ("trusted", "refined"):
            self.assertEqual(run_product(self.data, "equipment", stage, triggered, 1, token), token)
        self.assertEqual(run_product(self.data, "equipment", "raw", "scheduled-A", 2), token)
        self.assertEqual(run_product(self.data, "equipment", "trusted", triggered, 2, token), token)
        self.assertEqual(token["release_id"], original)
        _, warehouse = product_paths(self.data)
        summary = summaries(read_events(journal_for(warehouse)))[0]
        self.assertEqual(summary["release_id"], original)
        self.assertEqual(summary["build_match"], "scheduled")
        from watermark_console.server import Watermark
        from unittest.mock import patch

        with patch.dict("os.environ", WATERMARK_DATA=str(self.data), PIPE_STATE_DIR=str(self.root / "state")):
            view = Watermark(self.example, warehouse).deliveries(summary["run"])
            self.assertEqual(
                view["lineage"]["peak_temp"]["value"], [{"table": "trusted_equipment", "column": "temperature"}]
            )
        with duckdb.connect(str(warehouse), read_only=True) as con:
            self.assertEqual(
                con.execute("SELECT * FROM refined_equipment ORDER BY site").fetchall(),
                [("north", 2, 12), ("south", 1, -1)],
            )
            self.assertEqual(con.execute("SELECT count(*) FROM watermark_state.stages").fetchone(), (3,))

    def test_orphaned_generated_dag_is_removed_on_restart(self) -> None:
        """Remove stale generated DAG files during restart while retaining the active product's three layers."""
        bootstrap(self.data, self.example)
        orphan = self.data / "airflow-dags/unregistered_raw.py"
        orphan.touch()
        bootstrap(self.data, self.example)
        self.assertFalse(orphan.exists())
        self.assertEqual(len(list(orphan.parent.glob("*.py"))), 3)
