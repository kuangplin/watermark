"""Check actual bytes as well as the verifier's independently generated deliveries."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import LocalDelivery
from harness.acceptance import verify
from harness.contracts import validate
from pipelines.common.release import capture, materialize
from tests.test_acceptance_generic import install_models, packet_contract
from watermark_console.inputs import preview


class DelimitedTests(unittest.TestCase):
    """A tab-separated source should behave like a comma-separated source."""

    def test_external_file(self) -> None:
        """Guard against the reader and fixture writer agreeing on the wrong delimiter."""
        with TemporaryDirectory() as folder:
            path = Path(folder) / "samples.tsv"
            original = b'ok\tpacket_id\tsize_bytes\tarrival\ntrue\t"alpha\tbeta"\t17\t2026-08-03\n'
            path.write_bytes(original)
            source = LocalDelivery(path, validate(packet_contract("tsv")))
            payload = source.capture()
            self.assertEqual(payload, original)
            path.write_bytes(b"replaced")
            packet, arrival, size, ok = next(source.rows(payload))
            self.assertEqual((packet, str(arrival), size, ok), ("alpha\tbeta", "2026-08-03", 17, True))
            path.write_bytes(original)
            sample = preview(None, [path], "", "")
            self.assertEqual(sample["columns"], ["ok", "packet_id", "size_bytes", "arrival"])
            self.assertEqual(sample["rows"], [["true", "alpha\tbeta", "17", "2026-08-03"]])

    def test_same_approved_results(self) -> None:
        """Exercise identical acceptance expectations and recovery for both encodings."""
        for kind in ("csv", "tsv"):
            with self.subTest(kind=kind), TemporaryDirectory() as folder:
                contract = validate(packet_contract(kind))
                install_models(Path(folder), contract)
                report = verify(Path(folder), contract, seed=42)
                self.assertTrue(report["passed"], report)
                self.assertTrue(any("process kill" in check for check in report["checks"]))
                self.assertTrue(any("malformed input" in check for check in report["checks"]))

    def test_watched_file(self) -> None:
        """Resolve the scheduled suffix from the same format definition."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            install_models(root, validate(packet_contract("tsv")))
            layer = root / "pipelines/raw/packets/layer.yaml"
            with layer.open("a") as output:
                output.write("file_watch:\n  pattern: input-%Y%m%d.tsv\n  deadline_seconds: 90\n")
            packed, payload = capture(root / "contracts/packets/contract.yaml", root, None)
            manifest = json.loads(packed)
            self.assertEqual(payload, b"")
            self.assertEqual(manifest["input_mode"], "watched_file")
            self.assertEqual(manifest["input_name"], "packets.tsv")
            materialize(root / "restored", manifest)

    def test_unknown_format(self) -> None:
        """An arbitrary name cannot enable a new reader."""
        with self.assertRaisesRegex(ValueError, "source.kind"):
            validate(packet_contract("unknown"))
