"""Separate deterministic fixture tests from checks requiring a published warehouse."""

import json, subprocess, sys, unittest, fcntl, duckdb
from unittest.mock import patch
from graph import ROOT, compile_graph, M, sql, entities
from gate import verify, freshness
from run import reconcile, check_dates, status, virtual, warehouse_reports, build
from contracts import trace_schema, model_schema
from graph import expression, metrics
from pathlib import Path
from tempfile import TemporaryDirectory


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.data = trace_schema.validate_json((ROOT / "fixture.json").read_bytes())
        self.db = duckdb.connect()
        self.db.execute((ROOT / "seed.sql").read_text())
        for name in entities:
            self.db.execute(f"create view refined_{name} as select * from {name}")

    def tearDown(self) -> None:
        self.db.close()

    def compile(self) -> str:
        return compile_graph(self.db, self.data["releases"])[2]


class Offline(Fixture):
    """Never open the local warehouse or run a publisher in a Git hook."""

    def test_approved_inputs(self) -> None:
        verify(M)

    def test_totals(self) -> None:
        rows = self.data["results"]
        self.assertEqual(rows["Total"]["rows"][0][1:9], [810, 80, 65, 665, 8, 4, 3, 166.25])
        self.assertEqual([r[4] for r in rows["Week"]["rows"]], [360, 305])
        self.assertEqual(reconcile(self.data["bindings"], rows), 6)
        for table in entities:
            self.assertIn("refined_" + table, self.data["native"])

    def test_duplicate(self) -> None:
        self.db.execute("insert into campaigns select * from campaigns limit 1")
        with self.assertRaisesRegex(ValueError, "Nonunique"):
            self.compile()

    def test_orphan(self) -> None:
        self.db.execute("delete from customers where customer_id='C1'")
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.compile()

    def test_late(self) -> None:
        joins = self.compile()
        self.db.execute("insert into refunds values ('R4','L1','2026-12-07',30)")
        self.assertEqual(self.db.execute(sql("Week", joins)).fetchall()[0][4], 360)
        self.db.execute("update refunds set posted='2026-12-06' where refund_id='R4'")
        self.assertEqual(self.db.execute(sql("Week", joins)).fetchall()[0][4], 330)

    def test_zero(self) -> None:
        joins = self.compile()
        self.db.execute("update purchases set gross=0")
        self.assertIsNone(self.db.execute(sql("", joins)).fetchall()[0][-1])

    def test_stale(self) -> None:
        with self.assertRaisesRegex(ValueError, "Stale"):
            freshness({"refunds": "2026-12-05"}, ["refunds"], M["as_of"])

    def test_unapproved(self) -> None:
        with patch("gate.manifest", return_value={}):
            with self.assertRaisesRegex(ValueError, "Reapproval"):
                verify(M)

    def test_mismatch(self) -> None:
        self.data["bindings"].pop()
        with self.assertRaises(ValueError):
            reconcile(self.data["bindings"], self.data["results"])

    def test_missing_or_duplicate_group(self) -> None:
        results = self.data["results"]
        results["Store"]["rows"].append(results["Store"]["rows"][0])
        with self.assertRaisesRegex(ValueError, "Invalid groups"):
            reconcile(self.data["bindings"], results)
        del results["Store"]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            reconcile(self.data["bindings"], results)

    def test_corrupt_binding(self) -> None:
        rows = self.data["bindings"]
        for field, value, error in [
            ("gross", "999", "Conflicting sale"),
            ("refund", "R1", "Duplicate refund"),
        ]:
            duplicate = {**rows[0], field: value}
            with self.assertRaisesRegex(ValueError, error):
                reconcile(rows + [duplicate], self.data["results"])

    def test_ignore_sale_outside_window(self) -> None:
        rows = self.data["bindings"]
        self.assertEqual(
            reconcile([*rows, {**rows[0], "sold": "2026-11-22"}], self.data["results"]), 6
        )

    def test_wrong_measure(self) -> None:
        self.data["results"]["Total"]["rows"][0][4] = 825
        with self.assertRaisesRegex(ValueError, "Metric mismatch"):
            reconcile(self.data["bindings"], self.data["results"])

    def test_campaign_and_refund_dates(self) -> None:
        joins = self.compile()
        self.db.execute("update refunds set posted='2026-11-01'")
        with self.assertRaisesRegex(ValueError, "Early"):
            check_dates(self.db, joins)
        self.db.execute("update events set ends='2026-11-01'")
        with self.assertRaisesRegex(ValueError, "Campaign"):
            check_dates(self.db, joins)

    def test_bad_contract(self) -> None:
        with self.assertRaises(ValueError):
            model_schema.validate_python({**M, "metrics": {"X": ["invalid", "gross", "USD"]}})
        with patch.dict(metrics, {"Loop": ("subtract", "Loop,Returns", "USD")}):
            with self.assertRaisesRegex(ValueError, "Invalid dependency"):
                expression("Loop")
        with patch.dict(metrics, {"Bad": ("ratio", "Returns", "USD")}):
            with self.assertRaisesRegex(ValueError, "ratio"):
                expression("Bad")

    def test_no_pii_even_if_committed(self) -> None:
        msg = {
            "active": "v1",
            "report": {"release_id": "v1", "publication": "committed"},
            "governance": {"contains_pii": True},
        }
        with patch("run.subprocess.check_output", return_value=json.dumps(msg)):
            with self.assertRaisesRegex(ValueError, "Ineligible"):
                status()

    def test_ambiguous_key(self) -> None:
        self.db.execute(
            "create or replace view refined_stores as select store_id as customer_id from stores"
        )
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.compile()

    def test_unmapped_metric(self) -> None:
        with patch.dict(metrics, {"Unknown": ("sum", "missing", "USD")}):
            with self.assertRaisesRegex(ValueError, "Unmapped metric"):
                self.compile()

    def test_failed_shapes(self) -> None:
        with patch("graph.validate", return_value=(False, None, "Invalid shape")):
            with self.assertRaisesRegex(ValueError, "Invalid shape"):
                self.compile()


class Live(Fixture):
    """Run separately because these cases require local data, Ontop or both."""

    def test_release_guards(self) -> None:
        releases = self.data["releases"]
        releases["stores"]["run"] = "00000000-0000-0000-0000-000000000000"
        with self.assertRaisesRegex(ValueError, "Missing publication"):
            warehouse_reports(releases)
        releases["stores"]["release"] = "other"
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            warehouse_reports(releases)

    def test_source_changed_midflight(self) -> None:
        with (
            patch("run.status", side_effect=[self.data["releases"], {}]),
            patch("run.virtual", return_value=self.data),
        ):
            with self.assertRaisesRegex(ValueError, "Source changed"):
                build()

    def test_ontop_failure_and_missing_sql(self) -> None:
        with TemporaryDirectory() as temp, patch("run.subprocess.run") as cli:
            for code, error in [(1, RuntimeError), (0, ValueError)]:
                cli.return_value = subprocess.CompletedProcess(["ontop"], code, "", "failed")
                with self.assertRaises(error):
                    virtual("", "", Path(temp))

    def test_delivery_mismatch(self) -> None:
        with TemporaryDirectory() as temp, patch("run.project", Path(temp)):
            delivery = Path(temp) / "pipelines/purchases/input.csv"
            delivery.parent.mkdir(parents=True)
            source = ROOT / "project/pipelines/purchases/input.csv"
            delivery.write_text(source.read_text().replace(",200,", ",201,"))
            with self.assertRaisesRegex(ValueError, "Delivery mismatch"):
                warehouse_reports(self.data["releases"])

    def test_lock_and_crash(self) -> None:
        file = ROOT / "trace.json"
        before = file.read_bytes()
        with (ROOT / ".writer").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            p = subprocess.run([sys.executable, "run.py"], capture_output=True, cwd=ROOT)
            self.assertIn(b"BlockingIOError", p.stderr)
        # Crash after staging, just before the atomic rename.
        p = subprocess.run(
            [
                sys.executable,
                "-c",
                """import pathlib,runpy,os
pathlib.Path.replace=lambda *a:os._exit(81)
runpy.run_path('run.py',run_name='__main__')""",
            ],
            cwd=ROOT,
            timeout=100,
        )
        self.assertEqual(p.returncode, 81)
        self.assertEqual(file.read_bytes(), before)
        subprocess.run([sys.executable, "run.py"], cwd=ROOT, check=True, timeout=100)
        self.assertFalse((ROOT / ".pending").exists())
        self.assertNotEqual(file.read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
