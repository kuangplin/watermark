"""Exercise factory creation and registration in isolated workspaces."""

import argparse
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cli import names, register, worker_command
from harness.contracts import read_contract


class FactoryTests(unittest.TestCase):
    """Check installed contracts and CLI behavior across factory operations."""

    def setUp(self) -> None:
        """Create a temporary workspace, state directory and JSON equipment contract."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.workspace = self.base / "workspace"
        self.path = self.base / "contract.json"
        self.contract = read_contract(
            Path(__file__).resolve().parents[1] / "demo/equipment/contracts/equipment/contract.yaml"
        )
        self.path.write_text(json.dumps(self.contract))
        self.enter_state = patch.dict(os.environ, PIPE_STATE_DIR=str(self.base / "state"))
        self.enter_state.start()
        self.addCleanup(self.enter_state.stop)

    def test_registration_is_domain_neutral_idempotent_and_preserves_column_order(self) -> None:
        """Allow registering the same agreement twice and protect its declared column sequence."""
        self.assertEqual(names(self.workspace), [])
        register(self.workspace, "equipment", self.path)
        installed = self.workspace / "contracts/equipment/contract.yaml"
        self.assertEqual(read_contract(installed), self.contract)
        self.assertFalse(installed.with_suffix(".json").exists())
        self.path.write_text(json.dumps(dict(reversed(list(self.contract.items())))))
        register(self.workspace, "equipment", self.path)
        self.assertEqual(names(self.workspace), ["equipment"])
        output = self.contract["output"]
        output["columns"] = {"site": "VARCHAR", "peak_temp": "BIGINT", "reading_count": "BIGINT"}
        self.path.write_text(json.dumps(self.contract))
        with self.assertRaisesRegex(ValueError, "Different contract"):
            register(self.workspace, "equipment", self.path)

    def test_registration_refreshes_managed_maps_without_overwriting_author_notes(self) -> None:
        """Refresh directory and layer tables while keeping the text around each table."""
        register(self.workspace, "equipment", self.path)
        for folder in ("contracts/equipment", "pipelines/raw/equipment"):
            guide = self.workspace / folder / "README.md"
            guide.write_text("Author introduction.\n" + guide.read_text() + "Author conclusion.\n")
            (guide.parent / "notes.txt").write_text("Notes")
        register(self.workspace, "equipment", self.path)
        for folder in ("contracts/equipment", "pipelines/raw/equipment"):
            text = (self.workspace / folder / "README.md").read_text()
            self.assertTrue(text.startswith("Author introduction.\n"))
            self.assertTrue(text.endswith("Author conclusion.\n"))
            self.assertEqual(text.count("[notes.txt](notes.txt)"), 1)

    def test_reject_duplicate_json_keys_and_mismatched_pipeline(self) -> None:
        """Leave the workspace empty after a duplicate field or mismatched product identifier."""
        self.path.write_text('{"version":1,"version":2}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            read_contract(self.path)
        self.path.write_text(json.dumps(self.contract))
        with self.assertRaisesRegex(ValueError, "differs"):
            register(self.workspace, "another", self.path)
        self.assertEqual(names(self.workspace), [])

    def test_registration_rejects_an_unsupported_contract_version(self) -> None:
        """Reject unknown contract versions before installing a product."""
        self.path.write_text(json.dumps({**self.contract, "version": 1}))
        with self.assertRaisesRegex(ValueError, "contract version 2"):
            register(self.workspace, "equipment", self.path)
        self.assertEqual(names(self.workspace), [])

    def test_worker_argv_preserves_argument_boundaries(self) -> None:
        """Preserve individual worker arguments and reject malformed command vectors."""
        self.assertEqual(worker_command('["a b", "--some-flag", "x y"]'), ["a b", "--some-flag", "x y"])
        for value in ("not json", "{}", "[]", '[""]', "42", '["runner",1]'):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                worker_command(value)
