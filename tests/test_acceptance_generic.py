"""Verify candidate models against packet fixtures across supported source formats."""

from __future__ import annotations

import copy
import subprocess
import tempfile
import typing
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import acceptance
from harness.contracts import modules
from harness.metadata import parse_yaml, yaml_text
from pipelines.common.product_layout import generated_files
from tests.product_fixture import write_product


def packet_contract(kind: typing.Any) -> dict[str, typing.Any]:
    """Build a packet-total contract for the requested source adapter."""
    return {
        "version": 2,
        "id": "packets",
        "intent": "Total accepted bytes by arrival date.",
        "source": {"kind": kind, **({"table": "samples"} if kind == "sqlite" else {})},
        "columns": {"packet_id": "VARCHAR", "arrival": "DATE", "size_bytes": "BIGINT", "ok": "BOOLEAN"},
        "key": ["packet_id"],
        "output": {"columns": {"arrival": "DATE", "accepted_bytes": "BIGINT"}, "key": ["arrival"]},
        "cases": [
            {
                "name": "distinct identical sizes, rejected packet and late arrival",
                "deliveries": [
                    [["a", "2026-08-03", 17, True], ["b", "2026-08-03", 17, True]],
                    [["a", "2026-08-03", 17, True], ["c", "2026-08-03", 130, False], ["d", "2026-08-01", 5, True]],
                ],
                "expected": [["2026-08-01", 5], ["2026-08-03", 34]],
            }
        ],
    }


def install_models(folder: typing.Any, contract: typing.Any) -> None:
    """Write the packet product and its accepted transforms into a fixture workspace."""
    write_product(folder, contract)
    model_sql = {
        "trusted_packets": """-- Keep one copy of each packet observation.
SELECT DISTINCT
    packet_id,
    arrival,
    size_bytes,
    ok
FROM raw_packets""",
        "refined_packets": """-- Total accepted packet sizes by arrival date.
SELECT
    arrival,
    CAST(SUM(size_bytes) AS BIGINT) AS accepted_bytes
FROM trusted_packets
WHERE ok
GROUP BY arrival""",
    }
    for name, module in modules(contract).items():
        path = folder / module
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(model_sql[name] + "\n", encoding="utf-8")


class GenericAcceptanceTests(unittest.TestCase):
    """Challenge the acceptance harness with valid and deliberately broken packet models."""

    def setUp(self) -> None:
        """Install the CSV packet candidate in a fresh snapshot."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.snapshot = Path(scratch.name) / "candidate"
        self.contract = packet_contract("csv")
        install_models(self.snapshot, self.contract)

    def test_approved_packet_semantics_on_all_adapters(self) -> None:
        """Require conflict and process-death evidence for SQLite, Pub/Sub and CSV packet deliveries."""
        for kind in ("sqlite", "pubsub", "csv"):
            with self.subTest(kind=kind):
                contract = packet_contract(kind)
                install_models(self.snapshot, contract)
                report = acceptance.verify(self.snapshot, contract, seed=184)
                self.assertTrue(report["passed"], report)
                self.assertEqual(report["seed"], 184)
                self.assertTrue(any("conflicting key" in check for check in report["checks"]))
                self.assertTrue(any("process kill" in check for check in report["checks"]))

    def test_single_approved_batch_preserves_size_and_handles_nullable_facts(self) -> None:
        """Keep nullable arrival facts in their approved batch and enforce the arrival-status check."""
        case = self.contract["cases"][0]
        case["deliveries"] = [[["a", None, 17, False], ["b", "2026-08-03", 17, True]]]
        case["expected"] = [["2026-08-03", 17]]
        schemas = {
            stage: {
                name: {"type": kind, "required": name != "arrival"} for name, kind in self.contract["columns"].items()
            }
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
            "-- Reject deliveries containing anything other than two packets.\nSELECT COUNT(*) AS records\nFROM incoming_packets\nHAVING COUNT(*) != 2\n"
        )
        (folder / "checks/arrival.sql").write_text(
            "-- Reject failed packets carrying an arrival date.\nSELECT *\nFROM incoming_packets\nWHERE NOT ok AND arrival IS NOT NULL\n"
        )
        report = acceptance.verify(self.snapshot, self.contract, seed=3)
        self.assertTrue(report["passed"], report)
        self.assertTrue(any("rejected by arrival_matches_status" in check for check in report["checks"]))

    def test_empty_approval_checks_invalid_input_without_claiming_a_conflict(self) -> None:
        """Exercise malformed input on an empty baseline without inventing a reorder or conflict."""
        self.contract["cases"] = [{"name": "empty batch", "deliveries": [[]], "expected": []}]
        write_product(self.snapshot, self.contract)
        report = acceptance.verify(self.snapshot, self.contract, seed=3)
        self.assertTrue(report["passed"], report)
        self.assertTrue(any("malformed input" in check for check in report["checks"]))
        self.assertFalse(any("conflicting key" in check for check in report["checks"]))
        self.assertFalse(any("reordered" in check for check in report["checks"]))

    def test_every_field_in_key_has_no_possible_fact_conflict(self) -> None:
        """Skip the conflicting-fact probe when the entire row constitutes the business key."""
        self.contract["key"] = list(self.contract["columns"])
        write_product(self.snapshot, self.contract)
        report = acceptance.verify(self.snapshot, self.contract, seed=4)
        self.assertTrue(report["passed"], report)
        self.assertFalse(any("conflicting key" in check for check in report["checks"]))

    def test_matching_grain_and_types_but_incorrect_values(self) -> None:
        """Reject a well-typed aggregate with the wrong values and identify its failed delivery."""
        refined = self.snapshot / modules(self.contract)["refined_packets"]
        refined.write_text(refined.read_text().replace("WHERE ok\n", ""))
        report = acceptance.verify(self.snapshot, self.contract, seed=42)
        self.assertFalse(report["passed"])
        self.assertIn("approved deliveries", report["failed"])
        self.assertIn("expected", report["error"])
        self.assertIsNotNone(report["failed_delivery"])

    def test_independent_approved_rows_drive_acceptance(self) -> None:
        """Use the owner's expected total even when the candidate computes a different value."""
        changed = copy.deepcopy(self.contract)
        changed["cases"][0]["expected"][0][1] = 123
        write_product(self.snapshot, changed)
        report = acceptance.verify(self.snapshot, changed, seed=42)
        self.assertFalse(report["passed"])
        self.assertIn("123", report["error"])

    def test_missing_model_cannot_clear_standards_gate(self) -> None:
        """Stop at SQL standards before executing a delivery with a missing model."""
        path = self.snapshot / modules(self.contract)["trusted_packets"]
        path.unlink()
        report = acceptance.verify(self.snapshot, self.contract, seed=42)
        self.assertEqual(report["failed"], "SQL standards")
        self.assertEqual(report["diagnostics"][0]["path"], "pipelines/trusted/packets/transform.sql")
        self.assertIsNone(report["failed_delivery"])

    def test_worker_that_commits_before_dying_cannot_pass(self) -> None:
        """Reject a simulated crash whose supposedly rolled-back transaction actually committed."""
        real_run = subprocess.run

        def commit_instead(command: typing.Any, *args: typing.Any, **kwargs: typing.Any) -> typing.Any:
            """Replace the simulated crash with a commit to challenge the rollback proof."""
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
