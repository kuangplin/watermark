"""Validate the generated layer definitions, approved bundle, and editable boundary."""
import ast
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import duckdb

from cli import register
from controller import jobs, runner
from harness.contracts import model_inputs, modules, read_contract
from harness.metadata import parse_yaml
from pipelines.common.product_layout import generated_files, read_files


EQUIPMENT = Path(__file__).resolve().parents[1] / "demo/equipment"


class ProductLayoutTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "workspace"
        self.source = EQUIPMENT / "contracts/equipment/contract.yaml"
        self.contract = read_contract(self.source)

    def test_equipment_demo_is_a_complete_workspace(self):
        files = read_files(EQUIPMENT, self.contract)
        custom = "pipelines/refined/equipment/checks/positive_reading_count.sql"
        self.assertEqual(set(files), set(generated_files(self.contract)) | {custom})
        self.assertEqual(files[custom], (EQUIPMENT / custom).read_text())
        self.assertEqual(model_inputs(self.contract), {"trusted_equipment": "raw_equipment",
                                                       "refined_equipment": "trusted_equipment"})
        index = parse_yaml((EQUIPMENT / "pipelines/manifests/equipment.yaml").read_text())
        self.assertTrue((EQUIPMENT / index["contract"]).is_file())
        for stage, relative in index["layers"].items():
            path = EQUIPMENT / relative
            layer = parse_yaml(path.read_text())
            self.assertEqual(layer["dag_id"], f"equipment_{stage}")
            for field in ("dag", "ddl", "checks", "transform"):
                self.assertTrue((path.parent / layer[field]).is_file())
            tree = ast.parse((path.parent / layer["dag"]).read_text())
            call = tree.body[-1].value
            self.assertEqual([ast.literal_eval(arg) for arg in call.args], ["equipment", stage, layer["schedule"]])

    def test_registration_supports_empty_worker_baseline_and_protects_existing_sql(self):
        with patch.dict("os.environ", PIPE_STATE_DIR=str(self.root.parent / "state")):
            register(self.root, "equipment", self.source)
            with self.assertRaisesRegex(ValueError, "Missing product transformation"):
                read_files(self.root, self.contract)
            edits = {p: "-- existing transformation\n" for p in modules(self.contract).values()}
            runner.save_files(self.root, edits)
            register(self.root, "equipment", self.source)
            self.assertEqual(read_files(self.root, self.contract), generated_files(self.contract))
            self.assertEqual(runner.candidate_files(self.root, self.contract), edits)

    def test_rejects_missing_altered_or_redirected_product_references(self):
        shutil.copytree(EQUIPMENT, self.root)
        layer = self.root / "pipelines/raw/equipment/layer.yaml"
        original = layer.read_text()
        layer.write_text(original.replace("ddl.sql", "../different.sql"))
        with self.assertRaisesRegex(ValueError, "differs.*layer.yaml"):
            read_files(self.root, self.contract)
        layer.write_text("# local annotation\n" + original)
        self.assertIn("# local annotation", read_files(self.root, self.contract)[str(layer.relative_to(self.root))])
        check = layer.parent / "checks.sql"
        check.unlink()
        with self.assertRaisesRegex(ValueError, "Missing.*checks.sql"):
            read_files(self.root, self.contract)
        check.symlink_to(EQUIPMENT / check.relative_to(self.root))
        with self.assertRaisesRegex(ValueError, "symlink.*checks.sql"):
            read_files(self.root, self.contract)
        check.unlink()
        shutil.copyfile(EQUIPMENT / check.relative_to(self.root), check)
        model = self.root / modules(self.contract)["refined_equipment"]
        model.unlink()
        model.symlink_to(self.root / modules(self.contract)["trusted_equipment"])
        with self.assertRaisesRegex(ValueError, "symlink.*transform.sql"):
            read_files(self.root, self.contract)

    def test_layer_sql_enforces_required_columns_and_downstream_grain(self):
        with duckdb.connect(":memory:") as con:
            for layer, relation in (("raw", "raw_equipment"), ("trusted", "trusted_equipment"),
                                    ("refined", "refined_equipment")):
                folder = EQUIPMENT / f"pipelines/{layer}/equipment"
                con.execute((folder / "ddl.sql").read_text())
                con.execute((folder / "ddl.sql").read_text())
                schema = con.execute(f'DESCRIBE "{relation}"').fetchall()
                declared = self.contract["output" if layer == "refined" else "columns"]
                columns = declared["columns"] if layer == "refined" else declared
                self.assertEqual([(r[0], r[1]) for r in schema], list(columns.items()))
                values = ["north", 2, 12] if layer == "refined" else ["r1", "north", 12]
                con.executemany(f'INSERT INTO "{relation}" VALUES (?, ?, ?)', [values, values])
                errors = con.execute((folder / "checks.sql").read_text()).fetchall()
                self.assertEqual(len(errors), 0 if layer == "raw" else 2)
                values[1] = None
                with self.assertRaises(duckdb.ConstraintException):
                    con.execute(f'INSERT INTO "{relation}" VALUES (?, ?, ?)', values)

    def test_controller_verifies_and_installs_two_authored_transforms(self):
        with patch.dict("os.environ", PIPE_STATE_DIR=str(self.root.parent / "state")):
            register(self.root, "equipment", self.source)
            state = jobs.directory(self.root)
            job_id = runner.start(self.root, state, "equipment", 1, "approved equipment")

            def generate(job, context):
                self.assertEqual(context["acceptance_failure"]["missing_modules"], sorted(context["models"].values()))
                return {"action": "repair", "message": "Implement the agreed equipment result.", "edits": [
                    {"model": model, "sql": (EQUIPMENT / relative).read_text()}
                    for model, relative in context["models"].items()]}

            runner.run(state, job_id, generate=generate)
            job = jobs.read(state, job_id)
            self.assertEqual(job["status"], "accepted", job["detail"])
            receipt = json.loads((state / job_id / "receipt-1.json").read_text())
            self.assertTrue(receipt["passed"])
            installed = runner.apply(self.root, state, job_id)
            self.assertEqual(set(installed["installed"]), set(modules(self.contract).values()))
            self.assertEqual(read_files(self.root, self.contract), generated_files(self.contract))
