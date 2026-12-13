"""Build all 28 products from nothing. Never mutate the user's working delivery."""

from __future__ import annotations

import json
import sqlite3
import tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import duckdb

from meridian import WAREHOUSE
from meridian.__main__ import build, doctor
from meridian.build import cli, compile_project, freeze, products, publish, seed
from meridian.graph import compare, virtual
from meridian.reports import pipeline, reconcile
from meridian.runtime import Store
from meridian.tools import commands


class Integration(TestCase):
    """Proof requires real Watermark commands and a new Ontop query ID."""

    def test_rehearsal(self) -> None:
        """Adopt, publish, recompile, verify every receipt, then observe three forms of drift."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            seed(root)
            cli(root, "init")
            # Simulate interruption between generating the first product and publishing it.
            cli(
                root,
                "semantic",
                "adopt",
                "customers",
                "--table",
                "customers",
                "--key",
                "customer_id",
                "--owner",
                "loyalty",
                "--database",
                "legacy.duckdb",
                "--synthetic",
            )
            with self.assertRaisesRegex(ValueError, "already exists"):
                cli(
                    root,
                    "semantic",
                    "adopt",
                    "customers",
                    "--table",
                    "customers",
                    "--key",
                    "customer_id",
                    "--owner",
                    "loyalty",
                    "--database",
                    "legacy.duckdb",
                    "--synthetic",
                )
            report = build(root)
            self.assertEqual((report["products"], report["metrics"]), (28, 39))
            self.assertEqual(report["events"], {"Friends and Family": 65, "Winter Edit": 35})
            store = Store(root)
            self.assertTrue(store.live)
            self.assertEqual(doctor(root)["missingBuildTools"], [])
            self.assertEqual(compare(store)["virtual"]["id"], report["query"])
            selected = root / "current.json"
            previous = selected.stat().st_mtime_ns
            with duckdb.connect(str(store.finance)) as db:
                db.execute("UPDATE journal SET dollars=dollars+10 WHERE entry_id='02'")
            with self.assertRaisesRegex(ValueError, "Failed controls.*Sale lines"):
                compile_project(root)
            with (
                patch("meridian.runtime.SAMPLE", root / "held"),
                self.assertRaisesRegex(ValueError, "exporting"),
            ):
                freeze(root)
            self.assertFalse((root / "held").exists())
            with duckdb.connect(str(store.finance)) as db:
                db.execute("UPDATE journal SET dollars=dollars-10 WHERE entry_id='02'")
            with patch("meridian.graph.RUNTIME", root), self.assertRaisesRegex(ValueError, "runtime"):
                compile_project(root)
            self.assertEqual(selected.stat().st_mtime_ns, previous)
            self.assertEqual(compare(store)["virtual"]["id"], report["query"])
            rebuilt = compile_project(root)
            self.assertEqual(rebuilt["revision"], store.revision)
            self.assertNotEqual(rebuilt["query"], report["query"])
            # Ontop must use the JDBC read-only option while a Python reader holds the file.
            with store.db():
                self.assertNotEqual(compare(store, True)["virtual"]["id"], rebuilt["query"])
            # Export the sample to a separate folder and run it without the original warehouse.
            sample = root / "copy"
            with patch("meridian.runtime.SAMPLE", sample):
                freeze(root)
                self.assertFalse((sample / "metadata.ttl").read_text().endswith("\n\n"))
                self.assertEqual(compare(Store(root / "replay"))["events"], report["events"])
            self.assertEqual(len({v["run"] for v in store.catalog["products"].values()}), 28)
            for name in products():
                item = pipeline(store, name)
                self.assertEqual(item["layers"]["refined"]["publication"], "committed")
                self.assertEqual(item["layers"]["raw"]["publication"], "pending")
                self.assertIn("SQL standards", item["tests"])
                self.assertEqual(item["product"]["rows"], len(item["layers"]["refined"]["data"]["rows"]))
            self.assertTrue(commands(store))
            live = cli(
                root, "semantic", "measure", "meridian", "--metric", "net_sales", "--group-by", "week_id"
            )
            self.assertEqual(live["rows"], [["W1", 360], ["W2", 305]])
            with redirect_stdout(StringIO()):
                reviewed = publish(root)
            self.assertEqual(
                {p["run"] for p in reviewed.values()},
                {p["run"] for p in store.catalog["products"].values()},
            )
            # The source moves, while the stable report still answers the prior cohort.
            with duckdb.connect(str(store.legacy)) as db:
                db.execute("UPDATE customers SET tier='Basic' WHERE customer_id='C3'")
            self.assertFalse(reconcile(store)["passed"])
            with self.assertRaisesRegex(ValueError, "changed product"):
                publish(root)
            with self.assertRaisesRegex(ValueError, "no longer match"):
                compile_project(root)
            with duckdb.connect(str(store.legacy)) as db:
                db.execute("UPDATE customers SET tier='Guest' WHERE customer_id='C3'")
            with duckdb.connect(str(root / WAREHOUSE)) as db:
                db.execute("DELETE FROM pipeline_publications WHERE pipeline_id='purchases'")
            with self.assertRaisesRegex(ValueError, "Unconfirmed"):
                reconcile(store)
            with (
                redirect_stdout(StringIO()),
                self.assertRaisesRegex(ValueError, "Review publication for purchases"),
            ):
                publish(root)
            calls = (root / "commands.jsonl").read_text().splitlines()
            self.assertEqual(sum(json.loads(line)["args"][0] == "run" for line in calls), 28)
            with sqlite3.connect(root / ".watermark/local/scheduled-releases.sqlite") as registry:
                registry.execute("DELETE FROM active WHERE dag='purchases_raw'")
            with self.assertRaisesRegex(ValueError, "Release changed"):
                store.release()
            with patch("meridian.graph.RUNTIME", root), self.assertRaisesRegex(ValueError, "runtime"):
                virtual(store)
