"""Run the course, planner, controls and failure scenarios without Watermark or a JVM."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import duckdb
from pydantic import ValidationError
from rdflib import Graph

from meridian import WAREHOUSE
from meridian.agent import EVENT_QUESTION, WHY, ask, intent, vocabulary
from meridian.benchmark import evaluate, same
from meridian.build import Record, freeze, products, seed
from meridian.desk import CONSUMERS, STEPS, Role, Routing, advance, desk
from meridian.faults import FAULTS, experiment
from meridian.graph import EX, compare, lineage, materialize, template, totals, virtual
from meridian.reports import journal, legacy, pipeline, reconcile, trace
from meridian.runtime import SAMPLE, Store, measure, read
from meridian.tools import Request, execute


class Offline(TestCase):
    """A fresh learner uses real DuckDB with recorded Watermark and Ontop evidence."""

    def setUp(self) -> None:
        """Do not reuse learner decisions or mutate the checked-in sample."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root)

    def tool(self, **args: Any) -> Record:
        """Exercise the same typed boundary as HTTP."""
        return execute(self.store, Request.model_validate(args))

    def test_reports(self) -> None:
        """A week can match even when the calculation is wrong."""
        for period, expected in (
            ("both", [810, 730, 805, 665]),
            ("W1", [430, 400, 360, 360]),
            ("W2", [380, 330, 445, 305]),
        ):
            res = self.tool(action="legacy", period=period)
            self.assertEqual([r["value"] for r in res["reports"].values()], expected)
        case = self.tool(action="trace", name="L5")
        self.assertEqual(case["governed"]["rows"], [["L5", 115]])
        self.assertEqual([r[-1] for r in case["joined"]["rows"]], [130, 125])
        self.assertEqual(len(case["entries"]["rows"]), 3)
        with self.assertRaises(ValueError):
            trace(self.store, "L7")
        with self.assertRaises(ValueError):
            legacy(self.store, "W9")

    def test_controls(self) -> None:
        """Check independent policies and break only the journal to qualify an answer."""
        report = self.tool(action="checks")
        self.assertEqual(report["sale"], [["W1", 360], ["W2", 305]])
        self.assertEqual(report["posting"], [["W1", 400], ["W2", 265]])
        self.assertTrue(report["passed"])
        self.assertEqual(report["id"], reconcile(self.store)["id"])
        with duckdb.connect(str(self.store.finance)) as db:
            db.execute("UPDATE journal SET dollars=dollars+1 WHERE entry_id='02'")
            with self.assertRaises(ValueError):
                journal(db, "week")
        response = self.tool(action="ask", question="Net sales")
        self.assertEqual(response["status"], "Qualified")
        self.assertIsNone(response["answer"])
        with self.assertRaisesRegex(ValueError, "verify"):
            self.tool(action="compare")

    def test_digital_drift(self) -> None:
        """A bad digital rule must not inherit a passing sales reconciliation."""
        self.store.catalog["metrics"]["conversions"]["expression"] = "COUNT(*)"
        self.assertFalse(reconcile(self.store)["passed"])
        self.assertEqual(ask(self.store, "conversions")["status"], "Qualified")

    def test_all_contracts(self) -> None:
        """Check all product, model, metric, aggregation and filter combinations in the catalog."""
        info = self.tool(action="overview")
        self.assertFalse(info["live"])
        self.assertEqual(self.tool(action="history")["commands"], [])
        self.assertEqual(len(products()), 28)
        self.assertEqual(len(info["catalog"]["models"]), 9)
        self.assertEqual(len(info["catalog"]["metrics"]), 39)
        for name, p in products().items():
            x = self.tool(action="product", name=name)
            self.assertEqual(x["product"]["key"], p["key"])
            self.assertEqual(x["product"]["owner"], p["owner"])
            self.assertEqual(len(x["tests"]), 10)
            self.assertEqual(
                x["layers"]["refined"]["data"]["rows"], x["layers"]["source"]["data"]["rows"]
            )
            self.assertIn("resolved", [row[1] for row in x["layers"]["trusted"]["parents"]])
        with self.assertRaises(ValueError):
            pipeline(self.store, "missing")
        with self.store.db() as db:
            for key, spec in info["catalog"]["metrics"].items():
                model = info["catalog"]["models"][spec["model"]]
                total = measure(db, self.store.catalog, key)["rows"][0][0]
                for dimension in model["dimensions"]:
                    split = measure(db, self.store.catalog, key, (dimension,))
                    self.assertTrue(split["rows"])
                    if spec["operator"] in ("sum", "difference", "add"):
                        self.assertAlmostEqual(sum(r[1] for r in split["rows"]), total)
            for key, groups in (
                ("sales", ()),
                ("net_sales", ("channel", "channel")),
                ("stock_on_hand", ("week_id",)),
            ):
                with self.assertRaises(ValueError):
                    measure(db, self.store.catalog, key, groups)
        grouped = self.tool(
            action="metric", name="net_sales", group="week_id,channel", filters={"category": "Shoes"}
        )
        self.assertEqual(grouped["rows"], [["W1", "Online", 140], ["W2", "Online", 100]])
        self.assertEqual(grouped["params"], ["Shoes"])
        self.assertIn("JOIN", grouped["plan"])

    def test_gold(self) -> None:
        """Keep every numeric answer, named refusal and metric identity independently testable."""
        self.assertEqual(evaluate(self.store), dict(questions=76, metrics=39, refusals=14, failed=[]))
        self.assertFalse(same([[1, 2]], [[2, 1]]))
        self.assertFalse(same([[1]], []))
        self.assertFalse(same(0, 0.01))
        with patch(
            "meridian.benchmark.execute", return_value=dict(status="Unsupported", message="broken")
        ):
            self.assertTrue(evaluate(self.store)["failed"])

    def test_graphs(self) -> None:
        """The same graph pattern returns identical OPTIONAL row multiplicities."""
        proof = self.tool(action="graph")
        self.assertEqual(proof["materialized"]["triples"], 739)
        self.assertEqual(len(proof["virtual"]["bindings"]), 10)
        self.assertEqual(proof["events"], {"Friends and Family": 65, "Winter Edit": 35})
        self.assertIn("refined_membership", proof["virtual"]["sql"])
        self.assertIn("JOIN", proof["plan"])
        self.assertEqual(proof["materialized"]["variables"]["gross"]["column"], "gross")
        metadata = self.tool(action="lineage", name="net_sales")
        self.assertEqual(len(metadata["rows"]), 15)
        self.assertIn("rr:template", metadata["mappings"]["purchases"])
        self.assertEqual(str(template("http://test/{id}", {"id": "A B/C"})), "http://test/A%20B%2FC")
        with self.assertRaises(ValueError):
            virtual(self.store)
        with self.assertRaises(ValueError):
            lineage(self.store, "absent")
        with patch("meridian.graph.parse", return_value=Graph()), self.assertRaises(ValueError):
            lineage(self.store, "net_sales")

    def test_product_impact(self) -> None:
        """Check both directions independently against the authored model dependency lists."""
        models = self.store.catalog["models"]
        dependencies: dict[str, set[str]] = {}

        def upstream(name: str) -> set[str]:
            """Expand model inputs without consulting the RDF graph."""
            if name not in models:
                return {name}
            return set().union(*(upstream(s) for s in models[name]["sources"]))

        for name, metric in self.store.catalog["metrics"].items():
            dependencies[name] = upstream(metric["model"])
        for source in self.store.catalog["products"]:
            with self.subTest(product=source):
                result = self.tool(action="impact", name=source)
                self.assertEqual(
                    {name for name, _, _ in result["rows"]},
                    {name for name, inputs in dependencies.items() if source in inputs},
                )
        refunds = self.tool(action="impact", name="refunds")
        self.assertEqual(len(refunds["rows"]), 28)
        self.assertIn(["net_sales", "sales", "finance"], refunds["rows"])
        self.assertEqual(self.tool(action="impact", name="customers")["rows"], [])
        with self.assertRaisesRegex(ValueError, "Unknown product"):
            self.tool(action="impact", name="missing")

    def test_graph_drift(self) -> None:
        """Reject mappings to other tables, stale runs, malformed shares and contradictory facts."""
        saved = read(SAMPLE / "ontop.json")
        with (
            patch("meridian.graph.read", return_value=dict(saved, revision="stale")),
            self.assertRaisesRegex(ValueError, "different releases"),
        ):
            compare(self.store)
        with (
            patch("meridian.graph.read", return_value=dict(saved, bindings=saved["bindings"][:-1])),
            self.assertRaisesRegex(ValueError, "bindings differ"),
        ):
            compare(self.store)
        with (
            patch("meridian.graph.totals", return_value={}),
            self.assertRaisesRegex(ValueError, "event totals"),
        ):
            compare(self.store)
        for change in (dict(gross="0"), dict(amount="0"), dict(weight="90")):
            rows = saved["bindings"]
            with self.assertRaises(ValueError):
                totals(rows + [dict(rows[0], **change)])
        with self.assertRaises(ValueError):
            totals(saved["bindings"][1:-1] + [dict(saved["bindings"][0], weight="80")])
        text = (SAMPLE / "mapping.ttl").read_text()
        with self.store.db() as db:
            for bad in (
                text.replace("refined_customers", "customers"),
                text.replace("rr:subjectMap", "rr:unknown"),
            ):
                with self.assertRaises(ValueError):
                    materialize(db, bad)

    def test_agent(self) -> None:
        """Ordinary sales, overlaps, contribution math, lineage and missing comparisons stay distinct."""
        response = ask(self.store, WHY)
        self.assertEqual([d["effect"] for d in response["drivers"]], [-160, 10, 40])
        self.assertIn("No causal", response["message"])
        self.assertEqual(intent(self.store, EVENT_QUESTION).metric, "attributed_sales")
        owner = ask(self.store, "Who owns net sales?")
        self.assertIn("finance", owner["message"])
        for q in (
            "Why did net sales change?",
            "highest gross sales",
            "Who owns net sales by channel?",
            "Net sales by town",
            "Net sales for beauty previous week in store",
            "Why did online net sales for beauty decline last week?",
            "Why did net sales for guests decline last week?",
            "Which promotional events generated the highest net sales by channel?",
        ):
            self.assertEqual(ask(self.store, q)["status"], "Unsupported", q)
        ranked = ask(self.store, "Which promotional events generated the highest net sales by event?")
        self.assertEqual(ranked["intent"]["groups"], ("event_name",))
        self.assertEqual(ranked["status"], "Verified")
        with self.assertRaisesRegex(ValueError, "Ambiguous vocabulary"):
            vocabulary(f"""@prefix wm: <https://watermark.example/> .
            <{EX}metric/a> a wm:Metric ; wm:alias "same" .
            <{EX}metric/b> a wm:Metric ; wm:alias "same" .""")
        paths = self.tool(action="compare")
        self.assertEqual([r["value"] for r in paths["runs"]], [200, 100, 100, 100])
        self.assertEqual([r["passed"] for r in paths["runs"]], [False, True, True, True])
        self.assertEqual(paths["fixed"]["rows"], [["Friends and Family", 65], ["Winter Edit", 35]])

    def test_sandbox(self) -> None:
        """Test the actual injected values, recovery, invalid attempts and isolation."""
        original = reconcile(self.store)["id"]
        for key, f in FAULTS.items():
            with self.subTest(key=key):
                args = dict(action="incident", name=key, prediction=f.layer)
                outcome = self.tool(**args, command="run")
                self.assertTrue(outcome["correct"])
                self.assertNotEqual(outcome["before"], outcome["after"])
                restored = self.tool(**args, command="repair", proof=outcome["proof"])
                self.assertTrue(restored["repaired"])
        self.assertEqual(original, reconcile(self.store)["id"])
        self.assertEqual(experiment(self.store, "shift", "Graph")["after"]["net"], 665)
        self.assertEqual(experiment(self.store, "missing", "Finance")["after"]["net"], 680)
        for args in (
            {},
            {"command": "run", "name": "join"},
            {"command": "repair", "name": "join", "prediction": "Grain", "proof": "bad"},
        ):
            with self.assertRaises(ValueError):
                self.tool(action="incident", **args)
        with patch("meridian.faults.observe", return_value={}), self.assertRaises(ValueError):
            experiment(self.store, "shift", "Finance")

    def test_decisions(self) -> None:
        """Use the real durable desk to migrate, reload, change policy and roll back."""
        role: Role
        sequence = "discover adopt shadow approve certify switch switch switch deprecate retire propose review activate revert rollback".split()
        for index, step in enumerate(sequence):
            role = STEPS[step][0]
            choice = CONSUMERS[index - 5] if step == "switch" else ""
            report = self.tool(action="desk", command=step, expected=index, team=choice, role=role)
            self.assertEqual(report["seq"], index + 1)
            self.assertEqual(report["events"][0]["action"], step)
            if index == 5:
                self.assertEqual(report["phase"], "Partial cutover")
                self.assertEqual(report["consumers"][0]["current"], [360, 305])
                self.assertEqual(report["consumers"][1]["current"], [400, 330])
            if step == "activate":
                self.assertEqual(report["consumers"][2]["current"], [400, 265])
        held = desk(Store(self.root), "local")
        self.assertEqual(held["phase"], "Adopted")
        self.assertEqual(held["consumers"][0]["current"], [430, 380])
        self.assertEqual(desk(self.store, "fresh")["seq"], 0)
        self.assertEqual(desk(self.store, "local", command="reset", expected=15)["phase"], "Legacy")
        with self.assertRaisesRegex(ValueError, "Another tab"):
            desk(self.store, "local", command="reset", expected=15)
        with sqlite3.connect(self.root / "progress.sqlite") as db:
            db.execute("UPDATE decisions SET digest='bad' WHERE seq=4")
        with self.assertRaisesRegex(ValueError, "history changed"):
            desk(self.store, "local")

    def test_legacy_formula_drift(self) -> None:
        """A changed dashboard definition must invalidate the shadow comparison even with unchanged tables."""
        desk(self.store, "ops", "analyst", "discover", expected=0)
        desk(self.store, "ops", "engineer", "adopt", expected=1)
        shadow = desk(self.store, "ops", "analyst", "shadow", expected=2)
        with duckdb.connect(str(self.store.legacy)) as db:
            db.execute("CREATE OR REPLACE VIEW marketing_dashboard AS SELECT * FROM sales_dashboard")
        fresh = desk(self.store, "ops")
        self.assertNotEqual(shadow["evidence"]["id"], fresh["evidence"]["id"])
        self.assertFalse(fresh["healthy"])
        with self.assertRaises(ValueError):
            desk(self.store, "ops", "finance", "approve", expected=3)
        self.assertEqual(fresh["actions"][0]["id"], "recheck")
        self.assertEqual(desk(self.store, "ops", "analyst", "recheck", expected=3)["phase"], "Adopted")
        self.assertTrue(desk(self.store, "ops", "analyst", "shadow", expected=4)["healthy"])

    def test_offsetting_journal_changes_after_switch(self) -> None:
        """An unchanged grand total must not keep a moved consumer on a broken route."""
        self.assertIn("No decisions recorded.", self.tool(action="desk")["markdown"])
        for index, command in enumerate("discover adopt shadow approve certify switch".split()):
            desk(self.store, "ops", STEPS[command][0], command, "sales", index)
        with duckdb.connect(str(self.store.finance)) as db:
            db.execute("UPDATE journal SET dollars=dollars+10 WHERE entry_id='01'")
            db.execute("UPDATE journal SET dollars=dollars-10 WHERE entry_id='04'")
            self.assertEqual(db.execute("SELECT sum(dollars) FROM journal").fetchall(), [(665,)])
        held = self.tool(action="desk", learner="ops")
        self.assertFalse(held["healthy"])
        self.assertIsNone(held["consumers"][0]["current"])
        self.assertEqual(held["consumers"][1]["current"], [400, 330])
        self.assertIn("Held", held["markdown"])
        self.assertEqual([step["id"] for step in held["actions"]], ["rollback"])
        with self.assertRaisesRegex(ValueError, "Control failed"):
            desk(self.store, "ops", "operator", "switch", "marketing", 6)
        restored = desk(self.store, "ops", "operator", "rollback", expected=6)
        self.assertEqual(restored["consumers"][0]["current"], [430, 380])
        self.assertEqual(restored["phase"], "Adopted")

    def test_approval_guards(self) -> None:
        """Misordered, unauthorized, duplicate and stale approvals are blocked."""
        ok = dict(passed=True, id="A")
        with self.assertRaisesRegex(ValueError, "preceding"):
            advance(Routing(), "operator", "retire", "", ok)
        with self.assertRaisesRegex(ValueError, "Only"):
            advance(Routing(), "executive", "discover", "", ok)
        with self.assertRaisesRegex(ValueError, "Control failed"):
            advance(Routing(phase=2), "analyst", "shadow", "", dict(ok, passed=False))
        with self.assertRaisesRegex(ValueError, "Evidence changed"):
            advance(Routing(phase=3, approved="other"), "finance", "approve", "", ok)
        with self.assertRaisesRegex(ValueError, "active legacy"):
            advance(Routing(phase=5, moved=["sales"]), "operator", "switch", "sales", ok)

    def test_validation(self) -> None:
        """No caller-provided SQL, database path, arbitrary role or unbounded question."""
        for bad in (
            dict(action="delete"),
            dict(action="metric", sql="SELECT 1"),
            dict(action="desk", role="other"),
            dict(action="ask", question="x" * 301),
            dict(action="desk", learner="../old"),
        ):
            with self.assertRaises(ValidationError):
                Request.model_validate(bad)
        with self.assertRaisesRegex(ValueError, "Publish first"):
            freeze(self.root)
        (self.root / "bad.json").write_text("[]")
        with self.assertRaises(ValueError):
            read(self.root / "bad.json")
        dummy = self.root / WAREHOUSE
        dummy.parent.mkdir(parents=True)
        dummy.touch()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            Store(self.root)
        dummy.unlink()
        (self.root / "legacy.sha256").write_text("changed")
        with self.assertRaisesRegex(ValueError, "older"):
            seed(self.root)

    def test_lesson_coverage(self) -> None:
        """Every lesson has an actual route and a valid answer."""
        lessons = self.tool(action="guide")["lessons"]
        self.assertEqual(len(lessons), 22)
        self.assertEqual(len({x["title"] for x in lessons}), 22)
        for lesson in lessons:
            self.assertIn(lesson["correct"], range(len(lesson["choices"])))
            self.assertIn(
                lesson["page"],
                "legacy warehouse pipelines products metrics knowledge virtual agent operations compare failures desk".split(),
            )

    def test_evidence_integrity(self) -> None:
        """A broken deployment or changed artifact cannot trigger a silent fallback."""
        with (
            patch("meridian.runtime.inputs", return_value="bad"),
            self.assertRaisesRegex(ValueError, "Model or evidence"),
        ):
            Store(self.root)
        other = self.root / "sample"
        shutil.copytree(SAMPLE, other)
        with patch("meridian.runtime.SAMPLE", other):
            (other / "ontop.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "recorded sample"):
                Store(self.root)
        with duckdb.connect(str(self.store.legacy)) as db:
            db.execute("UPDATE purchases SET gross=gross+1 WHERE line_id='L1'")
        with self.assertRaisesRegex(ValueError, "Published values"):
            reconcile(self.store)
