import copy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.product_fixture import write_product
from harness import acceptance
from harness.contracts import modules
from harness.metadata import parse_yaml, yaml_text
from pipelines.common.product_layout import generated_files


def packet_contract(kind):
    return {
        "version": 2, "id": "packets", "intent": "Total accepted bytes by arrival date.",
        "source": {"kind": kind, **({"table": "samples"} if kind == "sqlite" else {})},
        "columns": {"packet_id": "VARCHAR", "arrival": "DATE", "size_bytes": "BIGINT", "ok": "BOOLEAN"},
        "key": ["packet_id"],
        "output": {"columns": {"arrival": "DATE", "accepted_bytes": "BIGINT"}, "key": ["arrival"]},
        "cases": [{
            "name": "distinct identical sizes, rejected packet and late arrival",
            "deliveries": [
                [["a", "2026-08-03", 17, True], ["b", "2026-08-03", 17, True]],
                [["a", "2026-08-03", 17, True], ["c", "2026-08-03", 130, False],
                 ["d", "2026-08-01", 5, True]],
            ],
            "expected": [["2026-08-01", 5], ["2026-08-03", 34]],
        }],
    }


def install_models(folder, contract):
    write_product(folder, contract)
    model_sql = {
        "trusted_packets": "SELECT DISTINCT packet_id, arrival, size_bytes, ok FROM raw_packets",
        "refined_packets": "SELECT arrival, CAST(SUM(size_bytes) AS BIGINT) AS accepted_bytes "
                           "FROM trusted_packets WHERE ok GROUP BY arrival",
    }
    for name, module in modules(contract).items():
        path = folder / module
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(model_sql[name] + "\n", encoding="utf-8")


class GenericAcceptanceTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.snapshot = Path(scratch.name) / "candidate"
        self.contract = packet_contract("csv")
        install_models(self.snapshot, self.contract)

    def test_approved_packet_semantics_on_all_adapters(self):
        for kind in ("sqlite", "pubsub", "csv"):
            with self.subTest(kind=kind):
                contract = packet_contract(kind)
                install_models(self.snapshot, contract)
                report = acceptance.verify(self.snapshot, contract, seed=184)
                self.assertTrue(report["passed"], report)
                self.assertEqual(report["seed"], 184)
                self.assertTrue(any("conflicting key" in check for check in report["checks"]))
                self.assertTrue(any("process kill" in check for check in report["checks"]))

    def test_single_approved_batch_preserves_size_and_handles_nullable_facts(self):
        case = self.contract["cases"][0]
        case["deliveries"] = [[["a", None, 17, False], ["b", "2026-08-03", 17, True]]]
        case["expected"] = [["2026-08-03", 17]]
        schemas = {
            stage: {name: {"type": kind, "required": name != "arrival"}
                    for name, kind in self.contract["columns"].items()}
            for stage in ("raw", "trusted")
        }
        write_product(self.snapshot, self.contract)
        for path, content in generated_files(self.contract, schemas).items():
            (self.snapshot / path).write_text(content)
        folder = self.snapshot / "pipelines/raw/packets"
        meta = parse_yaml((folder / "layer.yaml").read_text())
        meta["custom_checks"] = [
            {"name": "exact_pair", "sql": "checks/pair.sql"},
            {"name": "arrival_matches_status", "sql": "checks/arrival.sql"},
        ]
        (folder / "layer.yaml").write_text(yaml_text(meta))
        (folder / "checks").mkdir()
        (folder / "checks/pair.sql").write_text(
            "SELECT COUNT(*) AS records FROM incoming_packets HAVING COUNT(*) != 2\n")
        (folder / "checks/arrival.sql").write_text(
            "SELECT * FROM incoming_packets WHERE NOT ok AND arrival IS NOT NULL\n")
        report = acceptance.verify(self.snapshot, self.contract, seed=3)
        self.assertTrue(report["passed"], report)
        self.assertTrue(any("rejected by arrival_matches_status" in check for check in report["checks"]))

    def test_empty_approval_checks_invalid_input_without_claiming_a_conflict(self):
        self.contract["cases"] = [{"name": "empty batch", "deliveries": [[]], "expected": []}]
        write_product(self.snapshot, self.contract)
        report = acceptance.verify(self.snapshot, self.contract, seed=3)
        self.assertTrue(report["passed"], report)
        self.assertTrue(any("malformed input" in check for check in report["checks"]))
        self.assertFalse(any("conflicting key" in check for check in report["checks"]))
        self.assertFalse(any("reordered" in check for check in report["checks"]))

    def test_every_field_in_key_has_no_possible_fact_conflict(self):
        self.contract["key"] = list(self.contract["columns"])
        write_product(self.snapshot, self.contract)
        report = acceptance.verify(self.snapshot, self.contract, seed=4)
        self.assertTrue(report["passed"], report)
        self.assertFalse(any("conflicting key" in check for check in report["checks"]))

    def test_matching_grain_and_types_but_incorrect_values(self):
        refined = self.snapshot / modules(self.contract)["refined_packets"]
        refined.write_text(refined.read_text().replace("WHERE ok ", ""))
        report = acceptance.verify(self.snapshot, self.contract, seed=42)
        self.assertFalse(report["passed"])
        self.assertIn("approved deliveries", report["failed"])
        self.assertIn("expected", report["error"])
        self.assertIsNotNone(report["failed_delivery"])

    def test_independent_approved_rows_drive_acceptance(self):
        changed = copy.deepcopy(self.contract)
        changed["cases"][0]["expected"][0][1] = 123
        write_product(self.snapshot, changed)
        report = acceptance.verify(self.snapshot, changed, seed=42)
        self.assertFalse(report["passed"])
        self.assertIn("123", report["error"])

    def test_missing_model_cannot_clear_standards_gate(self):
        path = self.snapshot / modules(self.contract)["trusted_packets"]
        path.unlink()
        report = acceptance.verify(self.snapshot, self.contract, seed=42)
        self.assertEqual(report["failed"], "SQL standards")
        self.assertEqual(report["diagnostics"][0]["path"], "pipelines/trusted/packets/transform.sql")
        self.assertIsNone(report["failed_delivery"])

    def test_worker_that_commits_before_dying_cannot_pass(self):
        real_run = subprocess.run

        def commit_instead(command, *args, **kwargs):
            if "--crash-worker" not in command:
                return real_run(command, *args, **kwargs)
            _, db, source, snapshot = map(Path, command[-4:])
            acceptance.run_delivery(db, source, snapshot, self.contract)
            return subprocess.CompletedProcess(command, acceptance.CRASH_EXIT, "", "")

        with patch.object(subprocess, "run", side_effect=commit_instead):
            report = acceptance.verify(self.snapshot, self.contract, seed=42)
        self.assertFalse(report["passed"])
        self.assertIn("process kill", report["failed"])
        self.assertIn("after process death", report["error"])


if __name__ == "__main__":
    unittest.main()
