"""Verified Airflow packages pin each downstream attempt to its original raw delivery."""
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

import duckdb

from environment.prepare import bootstrap, current_releases, prepare
from environment.release import ROOT, capture, digest, materialize, product_paths, publish, run_product


class ProductScheduleTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.example = self.root / "example"
        copytree(ROOT / "examples/golden/equipment", self.example)
        self.data = self.root / "data"

    def capture(self):
        return capture(self.example / "contracts/equipment/contract.yaml", self.example, self.example / "input.csv")

    def test_product_bundle_rejects_an_untrusted_dag_and_preserves_yaml_comments(self):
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

    def test_promote_between_stages_restart_and_retry(self):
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
        self.assertEqual(current_releases(self.data)["equipment_raw"]["input_sha256"],
                         digest(b"reading_id,site,temperature\nad1,east,40\n"))
        with self.assertRaisesRegex(ValueError, "upstream delivery binding"):
            run_product(self.data, "equipment", "trusted", triggered, 1, {**token, "release_id": updated})
        for stage in ("trusted", "refined"):
            self.assertEqual(run_product(self.data, "equipment", stage, triggered, 1, token), token)
        self.assertEqual(run_product(self.data, "equipment", "raw", "scheduled-A", 2), token)
        self.assertEqual(run_product(self.data, "equipment", "trusted", triggered, 2, token), token)
        self.assertEqual(token["release_id"], original)
        _, warehouse = product_paths(self.data)
        with duckdb.connect(str(warehouse), read_only=True) as con:
            self.assertEqual(con.execute("SELECT * FROM refined_equipment ORDER BY site").fetchall(),
                             [("north", 2, 12), ("south", 1, -1)])
            self.assertEqual(con.execute("SELECT count(*) FROM watermark_state.stages").fetchone(), (3,))

    def test_upgrade_preserves_v1_warehouse_and_bindings(self):
        from environment.release import deliver
        v1 = ROOT / "tests/fixtures/equipment_v1"
        old = prepare(self.data, v1)
        receipt = deliver(self.data, "pipeline_delivery", "legacy-A", 1)
        bootstrap(self.data, self.example)
        self.assertEqual(product_paths(self.data)[0], self.data / "products/workspace")
        self.assertEqual(deliver(self.data, "pipeline_delivery", "legacy-A", 2)["release_id"], old)
        with self.assertRaisesRegex(ValueError, "deprecated"):
            deliver(self.data, "pipeline_delivery", "new-manual-run", 1)
        self.assertEqual(receipt["release_id"], old)
        self.assertTrue((self.data / "airflow-dags/pipeline_delivery.py").exists())
        self.assertTrue((self.data / "warehouse.duckdb").exists())
        self.assertFalse(product_paths(self.data)[1].exists())
