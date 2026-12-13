"""Exercise fail-closed metric, discovery, model and graph rules against tiny local tables."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import duckdb
from rdflib import Graph, URIRef, PROV, RDF

from adapters.duckdb_snapshot import profile, schema, Snapshot
from watermark_project.adoption import adopt
from watermark_project import bundle, knowledge, project


class SourceTests(unittest.TestCase):
    """Ensure discovery is advisory and snapshot capture cannot silently reshape a feed."""

    def setUp(self) -> None:
        """Keep a null, a missing parent and a duplicate for deterministic negative tests."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "old.duckdb"
        with duckdb.connect(str(self.path)) as con:
            con.execute("CREATE TABLE feed AS SELECT * FROM (VALUES ('A', 2),('B',3)) t(item_id,qty)")
            con.execute("CREATE TABLE sales AS SELECT * FROM (VALUES ('A', 1),('A',2),('C',NULL)) t(item_id,qty)")
            con.execute("CREATE VIEW v AS WITH t AS (SELECT * FROM feed) SELECT SUM(qty) FROM t")
            con.execute("CREATE TABLE empty_key AS SELECT '' AS item_id")

    def test_candidates(self) -> None:
        """Report CTE lineage, not just string matches, and report missing parents."""
        report = profile(self.path)
        self.assertEqual(report["views"]["v"]["sources"], ["feed"])
        self.assertEqual(report["tables"]["sales"]["columns"]["qty"]["nulls"], 1)
        self.assertIn(dict(source="sales", field="item_id", target="feed", unmatched=1), report["proposals"])
        with duckdb.connect(str(self.path)) as con, self.assertRaises(ValueError):
            schema(con, "v")

    def test_adoption_refusals(self) -> None:
        """Keep ambiguous, private, invalid and existing products out of automatic adoption."""

        def attempt(table: str = "feed", key: str = "item_id", owner: str = "finance", signed: bool = True) -> dict:
            """Hold all other parameters fixed while changing one decision."""
            return adopt(self.root, "items", "old.duckdb", table, key, owner, signed)

        for args in (
            dict(signed=False),
            dict(key="qty"),
            dict(table="sales"),
            dict(table="v"),
            dict(owner=" "),
            dict(table="empty_key"),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                attempt(**args)
        self.assertEqual(attempt()["rows"], 2)
        with self.assertRaisesRegex(ValueError, "exists"):
            attempt()
        path = self.root / "pipelines/items/pipeline.yaml"
        path.write_text(path.read_text().replace("old.duckdb", "old.csv"))
        with self.assertRaisesRegex(ValueError, "DuckDB snapshot"):
            project.compile_plan(self.root, "items")

    def test_freeze(self) -> None:
        """Require exact shape, reject nulls and enforce the encoded byte limit."""
        fields = {"item_id": "VARCHAR", "qty": "BIGINT"}
        for table, cols, limit in [("sales", fields, 500), ("feed", fields, 17), ("feed", {"item_id": "VARCHAR"}, 100)]:
            with self.subTest(table=table), self.assertRaises(ValueError):
                Snapshot(self.path, table, cols, ["item_id"], limit).read_bytes()
        self.assertEqual(
            Snapshot(self.path, "feed", fields, ["item_id"], 50).read_bytes(), b"item_id,qty\r\nA,2\r\nB,3\r\n"
        )


class BundleTests(unittest.TestCase):
    """Use real joins and hand-calculated controls for the governing rules."""

    def setUp(self) -> None:
        """These tables share one key. The second table can be removed to simulate a dropped join."""
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE refined_items AS SELECT * FROM (VALUES ('A', 0),('B',10)) t(item_id,qty)")
        self.db.execute("CREATE TABLE refined_prices AS SELECT * FROM (VALUES ('A', 5),('B',3)) t(item_id,price)")
        self.product: dict = dict(
            key="item_id",
            entity="Item",
            owner="ops",
            columns=dict(item_id="VARCHAR", qty="BIGINT"),
            release="abc",
            run="1",
            rows=2,
        )
        self.products: dict = dict(
            items=self.product,
            prices=dict(
                self.product,
                entity="Price",
                links=dict(item_id="items"),
                columns=dict(item_id="VARCHAR", price="BIGINT"),
            ),
        )
        self.model: dict = dict(key="item_id", anchor="items", sources=["items"], dimensions=["item_id"])
        self.sql = "SELECT item_id, qty FROM refined_items"
        self.models = {"lines": bundle.model_sql(self.db, "lines", self.model, self.sql, self.products, {})}
        self.metric: dict = dict(model="lines", unit="units", description="Units", owner="ops")
        self.metrics: dict = dict(
            units=dict(self.metric, sum="qty", aliases=["quantity"]), codes=dict(self.metric, distinct="item_id")
        )

    def test_names_and_operators(self) -> None:
        """Reject bad aliases, grain boundaries, units, missing fields and cyclical definitions."""
        for value in ([], ["a", "a"], ["a.b"], "field"):
            with self.assertRaises(ValueError):
                bundle.names(value, "fields")
        for broken in (
            {},
            {"sum": "qty", "distinct": "item_id"},
            {"sum": "item_id"},
            {"distinct": "unknown"},
            {"sum": "qty", "owner": ""},
            {"sum": "qty", "aliases": "x"},
            {"sum": "qty", "model": "other"},
            {"difference": ["units", "missing"]},
            {"add": ["units", "oops"]},
            {"ratio": ["units"]},
            {"ratio": ["units", "codes", "oops"]},
            {"add": ["units", "codes"], "unit": "USD"},
        ):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                bundle.expressions(dict(self.metrics, oops={**self.metric, **broken}), self.models)

    def test_null_division_and_filters(self) -> None:
        """An empty denominator gives SQL NULL and a filter value stays a bound value."""
        metrics = bundle.expressions(
            dict(
                self.metrics,
                per=dict(self.metric, ratio=["codes", "units"]),
                diff=dict(self.metric, difference=["units", "codes"]),
                total=dict(self.metric, add=["units", "codes"]),
            ),
            self.models,
        )
        catalog = dict(metrics=metrics, models=self.models)
        self.assertEqual(bundle.measure(self.db, catalog, "per", "item_id", "item_id=A")["rows"], [["A", None]])
        self.assertEqual(bundle.measure(self.db, catalog, "total", "", "")["rows"], [[12]])
        self.assertEqual(bundle.measure(self.db, catalog, "diff", "item_id", "item_id=O'Brien")["rows"], [])
        for args in (("no", "", ""), ("per", "store", ""), ("per", "", "item_id"), ("per", "", "extra=C")):
            with self.assertRaises(ValueError):
                bundle.measure(self.db, catalog, *args)

    def test_joins(self) -> None:
        """Enforce actual source lineage, nonrecursive SQL and full multiset key coverage."""
        joined = {**self.model, "sources": ["items", "prices"]}
        for opts, sql in [
            (joined, self.sql),
            (dict(self.model, sources=["unknown"]), self.sql),
            (dict(self.model, anchor="no"), self.sql),
            (self.model, "SELECT qty FROM refined_items"),
            (self.model, self.sql + " WHERE qty>0"),
            (joined, "SELECT i.item_id FROM refined_items i CROSS JOIN refined_prices p"),
            (self.model, "SELECT * FROM refined_prices"),
            (self.model, "DELETE FROM refined_items"),
        ]:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                bundle.model_sql(self.db, "a", opts, sql, self.products, {})
        latest = bundle.model_sql(
            self.db, "latest", dict(self.model, latest="qty"), self.sql + " WHERE qty=10", self.products, {}
        )
        self.assertIn("qty", latest["columns"])
        next_model = bundle.model_sql(
            self.db,
            "copy",
            dict(self.model, sources=["lines"]),
            "SELECT * FROM model_lines",
            self.products,
            self.models,
        )
        self.assertIn("model_lines AS", next_model["sql"])

    def test_links(self) -> None:
        """A valid declared key is insufficient if a child references a missing parent."""
        with patch.object(bundle, "visible_report", return_value=None), self.assertRaises(ValueError):
            bundle.validate_links(self.db, self.products)
        with patch.object(bundle, "visible_report", return_value=dict(run="1", release_id="abc")):
            bundle.validate_links(self.db, self.products)
            errors: list[dict] = [dict(rows=0), dict(links={"qty": "items"}), dict(links="bad")]
            for error in errors:
                with self.assertRaises(ValueError):
                    bundle.validate_links(self.db, dict(items={**self.product, **error}))
            self.db.execute("UPDATE refined_prices SET item_id='C' WHERE item_id='A'")
            with self.assertRaisesRegex(ValueError, "unmatched"):
                bundle.validate_links(self.db, self.products)

    def test_publication(self) -> None:
        """Certification requires a present contract with matching class, ownership and classification."""
        p = dict(key="item_id", entity="Item", owner="ops")
        for bad in ({}, dict(items=dict(p, entity="bad")), dict(items=p)):
            with self.assertRaises(ValueError), patch.object(bundle.operations, "active", return_value=(None, None)):
                bundle.bindings(Path("."), bad)
        with (
            patch.object(bundle.operations, "active", return_value=("id", {"a": 1})),
            patch.object(
                bundle.release, "validate_manifest", return_value=dict(id="items", columns={}, output={"columns": {}})
            ),
            self.assertRaisesRegex(ValueError, "Review"),
        ):
            bundle.bindings(Path("."), dict(items=p))

    def test_inferred_dependencies(self) -> None:
        """A transitive source is discoverable even when only the model directly uses it."""
        catalog = dict(
            name="test",
            version=1,
            products=self.products,
            models=self.models,
            metrics=bundle.expressions(self.metrics, self.models),
        )
        evidence = knowledge.artifacts(catalog)
        g = Graph().parse(data=evidence["metadata.ttl"], format="turtle")
        m = URIRef(knowledge.BASE + "test/metric/units")
        p = URIRef(knowledge.BASE + "test/product/items")
        self.assertIn((m, knowledge.WM.dependsOn, p), g)
        self.assertNotIn((m, PROV.wasDerivedFrom, p), g)
        self.assertIn((m, RDF.type, knowledge.WM.Metric), g)
        self.assertIn("prices_to_item_id", evidence["mapping.ttl"])
        with (
            patch.object(knowledge, "validate", return_value=(False, None, "missing owner")),
            self.assertRaisesRegex(ValueError, "owner"),
        ):
            knowledge.artifacts(catalog)
