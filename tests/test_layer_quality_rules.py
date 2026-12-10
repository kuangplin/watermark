"""Quality rules see the proposed layer and its own delivery's predecessor."""

from __future__ import annotations

import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import rows
from adapters.duckdb_analytics import connect
from harness.contracts import read_contract
from harness.metadata import parse_yaml, yaml_text
from harness.telemetry import journal_for, read_events
from pipelines.common.errors import QualityError
from pipelines.common.product_layout import generated_files
from pipelines.common.product_runtime import run_stage

DEMO = Path(__file__).resolve().parents[1] / "demo/equipment"


class LayerQualityTests(unittest.TestCase):
    """Check quality failures at the layer that owns the rule."""

    def setUp(self) -> None:
        """Install equipment transforms and create a controlled CSV source."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.contract = read_contract(DEMO / "contracts/equipment/contract.yaml")
        for path, text in generated_files(self.contract).items():
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        for stage in ("trusted", "refined"):
            model = self.folder(stage) / "transform.sql"
            model.write_bytes((DEMO / model.relative_to(self.work)).read_bytes())
        self.source = self.work / "source.csv"
        self.source.write_text("reading_id,site,temperature\nr1,north,12\n")
        self.db = self.work / "warehouse.duckdb"

    def folder(self, stage: str) -> typing.Any:
        """Locate the fixture directory for the selected equipment layer."""
        return self.work / "pipelines" / stage / "equipment"

    def configure(self, stage: str, rules: typing.Any, optional: typing.Any = ()) -> None:
        """Modify the layer quality declaration for the current scenario."""
        path = self.folder(stage) / "layer.yaml"
        metadata = parse_yaml(path.read_text())
        spec = self.contract["output"] if stage == "refined" else self.contract
        metadata["schema"] = {c: {"type": t, "required": c not in optional} for c, t in spec["columns"].items()}
        metadata["custom_checks"] = []
        for name, query in rules:
            filename = f"checks/{name}.sql"
            sql = path.parent / filename
            sql.parent.mkdir(exist_ok=True)
            sql.write_text(query)
            metadata["custom_checks"].append({"name": name, "sql": filename})
        path.write_text(yaml_text(metadata))

    def stage(self, stage: str, delivery: str = "A") -> typing.Any:
        """Run an equipment layer with the fixture's delivery identifier."""
        return run_stage(
            self.work,
            self.contract,
            self.db,
            stage,
            delivery,
            "release-" + delivery,
            self.source if stage == "raw" else None,
        )

    def test_snapshot_parity_multiple_rules_and_replay(self) -> None:
        """Run all declared checks on the delivery snapshot and return identical evidence on replay."""
        self.configure(
            "refined",
            [
                (
                    "upstream_parity",
                    "SELECT * FROM refined_equipment WHERE reading_count <> (SELECT count(*) FROM trusted_equipment)",
                ),
                ("positive_count", "SELECT * FROM refined_equipment WHERE reading_count < 1"),
            ],
        )
        self.stage("raw")
        self.source.write_text("reading_id,site,temperature\nr2,north,24\n")
        for stage in ("raw", "trusted", "refined"):
            self.stage(stage, "B")
        self.stage("trusted")
        result = self.stage("refined")
        self.assertEqual(result["publication"], "superseded")
        self.assertEqual(result["checks"][-2:], ["upstream_parity", "positive_count"])
        self.assertEqual(self.stage("refined"), result)

    def test_failed_rule_keeps_prior_publication_and_frozen_batch(self) -> None:
        """Retain the previous refined rows and frozen input when a later quality check rejects."""
        self.configure("raw", [("one_record", "SELECT count(*) FROM incoming_equipment HAVING count(*) <> 1")])
        for stage in ("raw", "trusted", "refined"):
            self.stage(stage)
        self.source.write_text("reading_id,site,temperature\n")
        for _ in range(2):
            with self.assertRaises(QualityError) as raised:
                self.stage("raw", "B")
            self.assertEqual(raised.exception.diagnostic["check_name"], "one_record")
            self.assertEqual(raised.exception.diagnostic["actual"], 1)
            self.source.write_text("reading_id,site,temperature\nr2,north,22\n")
        with connect(self.db) as con:
            self.assertEqual(con.execute("SELECT * FROM refined_equipment").fetchall(), [("north", 1, 12)])
            self.assertEqual(con.execute("SELECT count(*) FROM watermark_state.stages").fetchone(), (3,))

    def test_optional_values_on_new_release_after_existing_required_table(self) -> None:
        """Allow nullable output after a verified schema change from required to optional."""
        for stage in ("raw", "trusted", "refined"):
            self.stage(stage)
            self.configure(stage, [], ["peak_temp" if stage == "refined" else "temperature"])
        self.source.write_text("reading_id,site,temperature\nr2,south,\n")
        for stage in ("raw", "trusted", "refined"):
            result = self.stage(stage, "B")
        self.assertIn("schema_type_peak_temp", result["checks"])
        self.assertNotIn("schema_required_peak_temp", result["checks"])
        with connect(self.db) as con:
            self.assertEqual(
                con.execute("SELECT peak_temp FROM refined_equipment WHERE site='south'").fetchone(), (None,)
            )

    def test_required_transformed_null_diagnostic(self) -> None:
        """Identify the transformed column and count the unexpected null in the failure evidence."""
        self.stage("raw")
        self.stage("trusted")
        (self.folder("refined") / "transform.sql").write_text(
            "SELECT site, count(*) AS reading_count, NULL::BIGINT AS peak_temp FROM trusted_equipment GROUP BY site"
        )
        with self.assertRaises(QualityError) as raised:
            self.stage("refined")
        events = read_events(journal_for(self.db), getattr(raised.exception, "pipeline_run"))
        (failure,) = [e for e in events if e["stage"] == "refined" and e["event"] == "operation_failed"]
        self.assertEqual(
            (failure["check_name"], failure["field"], failure["actual"]),
            ("schema_required_peak_temp", "peak_temp", 1),
        )

    def test_invalid_rule_names_the_check_and_blocks_commit(self) -> None:
        """Identify the offending custom check for a forbidden dependency or invalid column."""
        for query, message in [
            ("SELECT * FROM trusted_equipment", "must read only"),
            ("SELECT absent_field FROM raw_equipment", "could not run"),
        ]:
            self.configure("raw", [("valid_payload", query)])
            with self.assertRaisesRegex(QualityError, message) as raised:
                self.stage("raw")
            self.assertEqual(raised.exception.diagnostic["check_name"], "valid_payload")
            with connect(self.db) as con:
                self.assertEqual(con.execute("SELECT count(*) FROM watermark_state.stages").fetchone(), (0,))

    def test_non_csv_optional_values(self) -> None:
        """Decode optional fields consistently for SQLite snapshots and Pub/Sub records."""
        for kind, payload in [
            ("pubsub", b'{"message_id":"1","data":{"reading_id":"r1","site":"x","temperature":null}}'),
            ("sqlite", b'["reading_id","site","temperature"]\n["r1","x",null]'),
        ]:
            contract = dict(self.contract, source={"kind": kind})
            self.assertEqual(list(rows(payload, contract, ["temperature"])), [("r1", "x", None)])
