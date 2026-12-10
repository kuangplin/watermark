import argparse
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cli import names, register, worker_command
from harness.contracts import read_contract
from harness.standards import python_check


class FactoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.workspace = self.base / "workspace"
        self.path = self.base / "contract.json"
        self.contract = read_contract(Path(__file__).resolve().parents[1] /
                                      "examples/golden/equipment/contracts/equipment/contract.yaml")
        self.path.write_text(json.dumps(self.contract))
        self.enter_state = patch.dict(os.environ, PIPE_STATE_DIR=str(self.base / "state"))
        self.enter_state.start()
        self.addCleanup(self.enter_state.stop)

    def test_registration_is_domain_neutral_idempotent_and_preserves_column_order(self):
        self.assertEqual(names(self.workspace), [])
        register(self.workspace, "equipment", self.path)
        self.path.write_text(json.dumps(dict(reversed(list(self.contract.items())))))
        register(self.workspace, "equipment", self.path)
        self.assertEqual(names(self.workspace), ["equipment"])
        output = self.contract["output"]
        output["columns"] = {"site": "VARCHAR", "peak_temp": "BIGINT", "reading_count": "BIGINT"}
        self.path.write_text(json.dumps(self.contract))
        with self.assertRaisesRegex(ValueError, "Different contract"):
            register(self.workspace, "equipment", self.path)

    def test_reject_duplicate_json_keys_and_mismatched_pipeline(self):
        self.path.write_text('{"version":1,"version":2}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            read_contract(self.path)
        self.path.write_text(json.dumps(self.contract))
        with self.assertRaisesRegex(ValueError, "differs"):
            register(self.workspace, "another", self.path)
        self.assertEqual(names(self.workspace), [])

    def test_core_cannot_import_concrete_warehouses(self):
        core = self.base / "factory_core"
        core.mkdir()
        (core / "misplaced.py").write_text("from adapters.duckdb_analytics import DuckDBWarehouse as Warehouse\n\nWH = Warehouse\n")
        issues = python_check(self.base)
        self.assertEqual([(i["path"], i["line"], i["code"]) for i in issues],
                         [("factory_core/misplaced.py", 1, "CORE_DEPENDENCY")])

    def test_worker_argv_preserves_argument_boundaries(self):
        self.assertEqual(worker_command('["a b", "--some-flag", "x y"]'), ["a b", "--some-flag", "x y"])
        for value in ("not json", "{}", "[]", '[""]', "42", '["runner",1]'):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                worker_command(value)
