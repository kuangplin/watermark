"""Require named acceptance failures to match the approved stage and check."""

import tempfile
import unittest
from pathlib import Path

from harness.acceptance import verify
from harness.contracts import validate
from harness.metadata import parse_yaml, yaml_text
from tests.test_acceptance_generic import install_models, packet_contract


class NamedRejectionTests(unittest.TestCase):
    """Challenge rejection fixtures against the packet size rule."""

    def setUp(self) -> None:
        """Install a packet baseline and a trusted check for oversized deliveries."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.contract = packet_contract("csv")
        self.fixture = {
            "name": "oversized packet",
            "baseline": self.contract["cases"][0]["name"],
            "stage": "trusted",
            "check": "packet_size_limit",
            "delivery": [["oversized", "2026-08-03", 501, True]],
        }
        self.contract["rejections"] = [self.fixture]
        install_models(self.root, self.contract)
        folder = self.root / "pipelines/trusted/packets"
        metadata_path = folder / "layer.yaml"
        metadata = parse_yaml(metadata_path.read_text())
        metadata["custom_checks"] = [{"name": "packet_size_limit", "sql": "checks/size.sql"}]
        metadata_path.write_text(yaml_text(metadata))
        (folder / "checks").mkdir()
        (folder / "checks/size.sql").write_text(
            "-- Reject packets over the approved size.\nSELECT *\nFROM trusted_packets\nWHERE size_bytes > 500\n"
        )

    def test_approved_rule_rejects_and_publication_survives(self) -> None:
        """Match the exact packet size check and preserve the baseline publication."""
        report = verify(self.root, validate(self.contract), seed=18)
        self.assertTrue(report["passed"], report)
        self.assertIn("oversized packet / trusted.packet_size_limit retains publication", report["checks"])

    def test_wrong_check_wrong_stage_and_unexpected_success_block_acceptance(self) -> None:
        """Reject an acceptance claim when the observed rule, stage or outcome differs from the agreement."""
        cases: list[tuple[dict[str, object], str]] = [
            ({"check": "different_rule"}, "got ('trusted', 'packet_size_limit')"),
            ({"stage": "raw"}, "got ('trusted', 'packet_size_limit')"),
            ({"delivery": []}, "delivery succeeded"),
        ]
        for overrides, message in cases:
            with self.subTest(overrides=overrides):
                self.contract["rejections"] = [dict(self.fixture, **overrides)]
                (self.root / "contracts/packets/contract.yaml").write_text(yaml_text(self.contract))
                report = verify(self.root, validate(self.contract), seed=18)
                self.assertFalse(report["passed"], report)
                self.assertIn("oversized packet", report["failed"])
                self.assertIn(message, report["error"])
                self.assertTrue(report["failed_delivery"])

    def test_check_execution_error_does_not_count_as_rejected_data(self) -> None:
        """Treat broken check SQL as an execution failure rather than evidence against a record."""
        query = self.root / "pipelines/trusted/packets/checks/size.sql"
        query.write_text(
            "-- Reject packets over the approved size.\nSELECT *\nFROM trusted_packets\nWHERE CASE WHEN size_bytes > 500 "
            "THEN CAST(packet_id AS BIGINT) > 0 ELSE FALSE END\n"
        )
        report = verify(self.root, validate(self.contract), seed=18)
        self.assertFalse(report["passed"], report)
        self.assertIn("oversized packet", report["failed"])
        self.assertIn("could not run", report["error"])

    def test_rejection_metadata_is_checked_before_execution(self) -> None:
        """Validate fixture references, identifiers and row shape before the verifier starts a delivery."""
        cases: list[dict[str, object]] = [
            {"baseline": "missing"},
            {"check": "bad name"},
            {"stage": "all"},
            {"delivery": [["missing fields"]]},
            {"name": self.fixture["baseline"]},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                validate(dict(self.contract, rejections=[dict(self.fixture, **overrides)]))
