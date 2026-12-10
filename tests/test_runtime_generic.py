"""Run arbitrary product models against typed inputs and inspect published results."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import typing
import unittest
from pathlib import Path

from adapters.records import InputError
from harness.pipeline import connect, product_revision, run_delivery
from harness.telemetry import journal_for, read_events, summaries
from pipelines.common.errors import QualityError
from pipelines.common.product_runtime import compile_stage_sql, run_stage
from tests.product_fixture import write_product


class GenericRuntimeTests(unittest.TestCase):
    """Verify model evaluation and publication using a small inventory product."""

    def setUp(self) -> None:
        """Create an inventory workspace and seed a single CSV record."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.db = self.work / "analytics.duckdb"
        self.csv = self.work / "input.csv"
        self.csv.write_text("device,active,quantity\nk1,true,2\n")
        self.model("inventory")

    def model(self, name: str, kind: str = "csv") -> None:
        """Install typed device models under the selected pipeline identity."""
        columns = {"device": "VARCHAR", "active": "BOOLEAN", "quantity": "BIGINT"}
        source = {"kind": kind}
        if kind == "sqlite":
            source["table"] = "devices"
        row = ["k1", True, 2]
        self.contract: dict[str, typing.Any] = {
            "version": 2,
            "id": name,
            "intent": "Copy each unique device observation.",
            "source": source,
            "columns": columns,
            "key": ["device"],
            "output": {"columns": columns.copy(), "key": ["device"]},
            "cases": [{"name": "single_device", "deliveries": [[row]], "expected": [list(row)]}],
        }
        write_product(self.work, self.contract)
        for layer, preceding in (("trusted", "raw"), ("refined", "trusted")):
            self.sql(layer, f"WITH seen AS (SELECT * FROM {preceding}_{name}) SELECT DISTINCT * FROM seen")

    def sql(self, layer: str, sql: str) -> None:
        """Replace a layer transform with SQL for the current scenario."""
        target = self.work / "pipelines" / layer / self.contract["id"] / "transform.sql"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(sql)

    def run_source(self, source: Path) -> str:
        """Deliver a fixture file into the temporary analytics warehouse."""
        return run_delivery(self.db, source, self.work, self.contract)

    def read(self, sql: str) -> list[tuple[typing.Any, ...]]:
        """Fetch warehouse results using an independent connection."""
        with connect(self.db) as con:
            return con.execute(sql).fetchall()

    def test_replay_and_namespaced_history(self) -> None:
        """Keep replay history separate for different products sharing a warehouse."""
        self.run_source(self.csv)
        last_inventory = self.run_source(self.csv)
        self.model("observations")
        self.csv.write_text("active,quantity,device\nfalse,-5,k1\n")
        run = self.run_source(self.csv)
        self.assertEqual(self.read("SELECT * FROM refined_inventory"), [("k1", True, 2)])
        self.assertEqual(self.read("SELECT count(*) FROM raw_inventory"), [(2,)])
        self.assertEqual(self.read("SELECT * FROM refined_observations"), [("k1", False, -5)])
        journal = journal_for(self.db)
        self.assertEqual(summaries(read_events(journal, run))[0]["pipeline"], "observations")
        history = summaries(read_events(journal, limit=1, pipeline="inventory"))
        self.assertEqual([item["run"] for item in history], [last_inventory])
        self.assertEqual(read_events(journal, run, pipeline="inventory"), [])

    def test_reserved_column_and_present_empty_text(self) -> None:
        """Handle reserved identifiers and distinguish a valid empty string from a missing field."""
        self.model("select")
        fields = {"order": "VARCHAR", "group": "BIGINT", "select": "BOOLEAN"}
        self.contract.update(columns=fields, key=["order"])
        self.contract["output"] = {"columns": fields.copy(), "key": ["order"]}
        row = ["", 1, True]
        self.contract["cases"] = [{"name": "empty id", "deliveries": [[row]], "expected": [list(row)]}]
        write_product(self.work, self.contract)
        self.csv.write_text("order,group,select\n,1,true\n  ,2,false\n")
        self.run_source(self.csv)
        self.assertEqual(self.read('SELECT * FROM refined_select ORDER BY "group"'), [("", 1, True), ("  ", 2, False)])
        self.csv.write_text("order,group,select\nid,1\n")
        with self.assertRaises(InputError) as caught:
            self.run_source(self.csv)
        self.assertEqual(caught.exception.diagnostic["rule"], "input_shape")

    def test_invalid_late_in_batch_retains_payload_and_last_publication(self) -> None:
        """Retain rejected input and prior output without leaking record contents into telemetry."""
        self.run_source(self.csv)
        records = "".join(f"dev{i},true,{i}\n" for i in range(1150))
        self.csv.write_text("device,active,quantity\n" + records + "secret,false,invalid\n")
        with self.assertRaises(InputError) as caught:
            self.run_source(self.csv)
        self.assertEqual(caught.exception.diagnostic["source_row"], 1152)
        self.assertEqual(self.read("SELECT count(*) FROM raw_inventory"), [(1,)])
        self.assertEqual(self.read("SELECT * FROM refined_inventory"), [("k1", True, 2)])
        with connect(self.db) as con:
            payload = con.execute(
                "SELECT payload FROM watermark_state.deliveries WHERE run_id=?",
                [getattr(caught.exception, "pipeline_run")],
            ).fetchone()
            assert payload is not None
        self.assertEqual(payload[0], self.csv.read_bytes())
        self.assertNotIn(
            "secret",
            json.dumps(read_events(journal_for(self.db), getattr(caught.exception, "pipeline_run"))),
        )

    def test_conflict_and_output_audits_hold_previous_transaction(self) -> None:
        """Preserve the last committed inventory rows after conflicting facts or output audit failures."""
        self.run_source(self.csv)
        name = self.contract["id"]
        for layer, bad, rule in [
            ("trusted", "SELECT * FROM raw_inventory", "trusted_identity"),
            ("refined", "SELECT *, quantity AS extra FROM trusted_inventory", "output_schema"),
            (
                "refined",
                "SELECT device, active, CAST(quantity AS INTEGER) AS quantity FROM trusted_inventory",
                "output_schema",
            ),
            (
                "refined",
                "SELECT device, active, CAST(NULL AS BIGINT) AS quantity FROM trusted_inventory",
                "output_null",
            ),
            ("refined", "SELECT t.* FROM trusted_inventory t CROSS JOIN (VALUES(1),(2)) v(i)", "output_grain"),
        ]:
            with self.subTest(layer=layer, rule=rule):
                self.model(name)
                self.sql(layer, bad)
                with self.assertRaises(QualityError) as caught:
                    self.run_source(self.csv)
                self.assertEqual(caught.exception.diagnostic["rule"], rule)
                self.assertEqual(self.read("SELECT count(*) FROM pipeline_publications"), [(1,)])
        self.model(name)
        self.csv.write_text("device,active,quantity\nk1,false,99\n")
        with self.assertRaises(QualityError) as conflict:
            self.run_source(self.csv)
        self.assertEqual(conflict.exception.diagnostic["rule"], "key_conflict")
        self.assertEqual(self.read("SELECT * FROM refined_inventory"), [("k1", True, 2)])

    def test_declared_dependency_applies_inside_cte_and_to_the_whole_statement(self) -> None:
        """Reject undeclared inputs even inside a CTE and disallow extra statements after a valid query."""
        for sql in (
            "WITH bad AS (SELECT * FROM unrelated) SELECT * FROM raw_inventory, bad",
            "SELECT * FROM raw_inventory; SELECT * FROM raw_inventory",
            "SELECT * FROM main.raw_inventory",
        ):
            with self.subTest(sql=sql):
                self.sql("trusted", sql)
                with self.assertRaises(ValueError):
                    compile_stage_sql(self.work, self.contract, "trusted")

    def test_sqlite_snapshot_replay_and_invalid_blob_retention(self) -> None:
        """Replay frozen SQLite rows and retain invalid blob input for diagnosis."""
        self.model("sensors", "sqlite")
        source = self.work / "devices.sqlite"
        con = sqlite3.connect(source)
        try:
            con.execute("CREATE TABLE devices(quantity INTEGER, device TEXT, active BOOLEAN)")
            con.execute("INSERT INTO devices VALUES (2, 'k1', 1)")
            con.commit()
            self.run_source(source)
            self.run_source(source)
            self.assertEqual(self.read("SELECT * FROM refined_sensors"), [("k1", True, 2)])
            self.assertEqual(self.read("SELECT count(*) FROM raw_sensors"), [(2,)])
            con.execute("INSERT INTO devices VALUES (?, 'other', 1)", [b"invalid"])
            con.commit()
            with self.assertRaises(InputError):
                self.run_source(source)
            self.assertEqual(
                self.read("SELECT count(*) FROM watermark_state.deliveries WHERE product='sensors'"), [(3,)]
            )
            self.assertEqual(self.read("SELECT * FROM refined_sensors"), [("k1", True, 2)])
        finally:
            con.close()

    def test_pubsub_replays_business_facts_and_rejects_malformed_envelopes(self) -> None:
        """Count redelivered messages in raw history while rejecting malformed message envelopes."""
        self.model("events", "pubsub")
        source = self.work / "capture.ndjson"
        fact = {"device": "k1", "active": True, "quantity": 2}
        source.write_text(
            "\n".join(json.dumps({"message_id": mid, "data": fact}) for mid in ("first", "redelivery")) + "\n"
        )
        self.run_source(source)
        self.run_source(source)
        self.assertEqual(self.read("SELECT count(*) FROM raw_events"), [(4,)])
        self.assertEqual(self.read("SELECT * FROM refined_events"), [("k1", True, 2)])
        source.write_text('{"message_id":"","data":{}}\n')
        with self.assertRaises(InputError):
            self.run_source(source)
        self.assertEqual(self.read("SELECT count(*) FROM raw_events"), [(4,)])

    def test_upstream_refined_uses_exact_prior_commit(self) -> None:
        """Pin the old published snapshot even after the public table advanced."""
        base = self.run_source(self.csv)
        self.csv.write_text("device,active,quantity\nk2,true,7\n")
        self.run_source(self.csv)
        self.model("observations")
        self.contract["source"] = {
            "kind": "pipeline",
            "product": "inventory",
            "layer": "refined",
        }
        write_product(self.work, self.contract)
        cli = Path(__file__).resolve().parents[1] / "cli.py"
        command = [
            sys.executable,
            str(cli),
            "--workspace",
            str(self.work),
            "ingest-upstream",
            "observations",
            str(self.db),
            "--upstream-run",
            base,
        ]
        response = subprocess.run(command, check=True, capture_output=True, text=True)
        run = json.loads(response.stdout)["run"]
        self.assertEqual(self.read("SELECT * FROM refined_observations"), [("k1", True, 2)])
        self.assertEqual(
            run,
            run_delivery(self.db, None, self.work, self.contract, upstream_run=base),
        )
        self.assertEqual(self.read("SELECT count(*) FROM raw_observations"), [(1,)])
        origin = summaries(read_events(journal_for(self.db), run))[0]["upstream"]
        self.assertEqual(
            (origin["product"], origin["layer"], origin["run"]),
            ("inventory", "refined", base),
        )
        self.assertIn("release_id", origin)
        lineage = subprocess.run(
            command[:4] + ["lineage", "observations", "--with-upstreams"],
            check=True,
            capture_output=True,
            text=True,
        )
        products = json.loads(lineage.stdout)["products"]
        self.assertEqual(set(products), {"observations", "inventory"})
        self.assertEqual(products["observations"]["upstream"]["layer"], "refined")
        self.assertEqual(products["observations"]["upstream"]["columns"]["quantity"], "quantity")

    def test_upstream_trusted_waits_for_the_selected_stage(self) -> None:
        """Reject an unfinished layer then consume trusted without requiring refined."""
        upstream = self.contract
        release = product_revision(self.work, upstream)
        raw = run_stage(self.work, upstream, self.db, "raw", "chosen", release, source=self.csv)
        self.model("observations")
        self.contract["source"] = {
            "kind": "pipeline",
            "product": "inventory",
            "layer": "trusted",
        }
        write_product(self.work, self.contract)
        with self.assertRaisesRegex(ValueError, "not committed"):
            run_delivery(self.db, None, self.work, self.contract, upstream_run=raw["run"])
        run_stage(self.work, upstream, self.db, "trusted", "chosen", release)
        run_delivery(self.db, None, self.work, self.contract, upstream_run=raw["run"])
        self.assertEqual(self.read("SELECT * FROM refined_observations"), [("k1", True, 2)])

    def test_upstream_rejects_unpinned_inputs_and_cycles(self) -> None:
        """Disallow file bypasses and fail closed on a cross-product dependency cycle."""
        upstream = self.contract
        self.model("observations")
        self.contract["source"] = {
            "kind": "pipeline",
            "product": "inventory",
            "layer": "refined",
        }
        write_product(self.work, self.contract)
        with self.assertRaisesRegex(ValueError, "upstream run"):
            run_delivery(self.db, self.csv, self.work, self.contract)
        upstream["source"] = {
            "kind": "pipeline",
            "product": "observations",
            "layer": "trusted",
        }
        write_product(self.work, upstream)
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            run_delivery(
                self.db,
                None,
                self.work,
                self.contract,
                upstream_run="00000000-0000-0000-0000-000000000001",
            )

    def test_upstream_prevents_downgrading_missing_or_sensitive_pinned_labels(self) -> None:
        """Use classification on the actual snapshot, not a current, less strict contract."""
        upstream = self.contract
        upstream["output"]["column_metadata"] = {
            "device": {"pii_basis": "indirect_identifier", "description": "May identify an individual."},
        }
        write_product(self.work, upstream)
        base = self.run_source(self.csv)
        upstream["output"]["column_metadata"]["device"]["pii_basis"] = "reviewed_non_identifying"
        write_product(self.work, upstream)
        newer = self.run_source(self.csv)
        self.model("observations")
        self.contract["source"] = {
            "kind": "pipeline",
            "product": "inventory",
            "layer": "refined",
        }
        self.contract["column_metadata"] = {
            "device": {"pii_basis": "reviewed_non_identifying", "description": "Nonpersonal device label."}
        }
        write_product(self.work, self.contract)
        with self.assertRaisesRegex(ValueError, "cannot downgrade pinned upstream PII"):
            run_delivery(self.db, None, self.work, self.contract, upstream_run=base)
        run_delivery(self.db, None, self.work, self.contract, upstream_run=newer)
        self.assertEqual(self.read("SELECT * FROM refined_observations"), [("k1", True, 2)])

    def test_verifier_exercises_pipeline_sources_with_synthetic_inputs(self) -> None:
        """Verify downstream SQL without requiring a production upstream delivery."""
        from harness.acceptance import verify

        self.model("observations")
        self.contract["source"] = {
            "kind": "pipeline",
            "product": "inventory",
            "layer": "refined",
        }
        write_product(self.work, self.contract)
        for layer, input_layer in (("trusted", "raw"), ("refined", "trusted")):
            self.sql(
                layer,
                "-- Keep each approved device record once.\n"
                f"SELECT DISTINCT\n    device,\n    active,\n    quantity\nFROM {input_layer}_observations;\n",
            )
        report = verify(self.work, self.contract, 23)
        self.assertTrue(report["passed"], report)
