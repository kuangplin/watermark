"""Run arbitrary product models against typed inputs and inspect published results."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.product_fixture import write_product
from adapters.records import InputError
from pipelines.common.errors import QualityError
from pipelines.common.product_runtime import compile_stage_sql
from harness.pipeline import connect, run_delivery
from harness.telemetry import journal_for, read_events, summaries


class GenericRuntimeTests(unittest.TestCase):
    """Verify model evaluation and publication using a small inventory product."""

    def setUp(self):
        """Create an inventory workspace and seed a single CSV record."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.db = self.work / "analytics.duckdb"
        self.csv = self.work / "input.csv"
        self.csv.write_text("device,active,quantity\nk1,true,2\n")
        self.model("inventory")

    def model(self, name, kind="csv"):
        """Install typed device models under the selected pipeline identity."""
        columns = {"device": "VARCHAR", "active": "BOOLEAN", "quantity": "BIGINT"}
        source = {"kind": kind}
        if kind == "sqlite":
            source["table"] = "devices"
        row = ["k1", True, 2]
        self.contract = {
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

    def sql(self, layer, sql):
        """Replace a layer transform with SQL for the current scenario."""
        target = self.work / "pipelines" / layer / self.contract["id"] / "transform.sql"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(sql)

    def run_source(self, source):
        """Deliver a fixture file into the temporary analytics warehouse."""
        return run_delivery(self.db, source, self.work, self.contract)

    def read(self, sql):
        """Fetch warehouse results using an independent connection."""
        with connect(self.db) as con:
            return con.execute(sql).fetchall()

    def test_replay_and_namespaced_history(self):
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

    def test_reserved_column_and_present_empty_text(self):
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

    def test_invalid_late_in_batch_retains_payload_and_last_publication(self):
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
                "SELECT payload FROM watermark_state.deliveries WHERE run_id=?", [caught.exception.pipeline_run]
            ).fetchone()[0]
        self.assertEqual(payload, self.csv.read_bytes())
        self.assertNotIn("secret", json.dumps(read_events(journal_for(self.db), caught.exception.pipeline_run)))

    def test_conflict_and_output_audits_hold_previous_transaction(self):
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

    def test_declared_dependency_applies_inside_cte_and_to_the_whole_statement(self):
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

    def test_sqlite_snapshot_replay_and_invalid_blob_retention(self):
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

    def test_pubsub_replays_business_facts_and_rejects_malformed_envelopes(self):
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
