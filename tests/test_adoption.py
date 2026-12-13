"""Exercise DuckDB discovery and native snapshot adoption through the public launcher."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import duckdb


class AdoptionTests(unittest.TestCase):
    """Keep the old warehouse alive while building a new product beside it."""

    def test_real_cli(self) -> None:
        """Profile a view, scaffold without CSV exports, publish and freeze one table."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()

            def cli(*args: str) -> dict:
                """Exercise the parser, project lock, services and JSON output."""
                result = subprocess.run(
                    [sys.executable, "-m", "watermark_project", str(root), *args],
                    cwd=Path(__file__).resolve().parents[1],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            cli("init")
            db = root / "legacy.duckdb"
            with duckdb.connect(str(db)) as con:
                con.execute("create table feed as select * from (values ('B',7),('A',3)) t(item_id,units)")
                con.execute("create view old_report as select sum(units) as sales from feed")
            report = cli("semantic", "profile", "--database", "legacy.duckdb")
            self.assertEqual(report["tables"]["feed"]["rows"], 2)
            self.assertEqual(report["views"]["old_report"]["sources"], ["feed"])
            cli(
                "semantic",
                "adopt",
                "items",
                "--database",
                "legacy.duckdb",
                "--table",
                "feed",
                "--key",
                "item_id",
                "--owner",
                "ops",
                "--synthetic",
            )
            self.assertFalse((root / "pipelines/items/input.csv").exists())
            cli("run", "items")
            self.assertEqual(cli("verify", "items", "--env", "local")["rows"], 2)
            package = root / "semantic/example"
            package.mkdir(parents=True)
            (package / "products.yaml").write_text("items: {key: item_id, entity: Item, owner: ops}\n")
            (package / "bundle.yaml").write_text("""version: 1
models:
  inventory: {key: item_id, anchor: items, sources: [items], dimensions: [item_id]}
metrics:
  units: {model: inventory, owner: ops, unit: units, sum: units, description: Units per item}
  styles: {model: inventory, owner: ops, unit: styles, distinct: item_id, description: Different styles}
  average: {model: inventory, owner: ops, unit: units, ratio: [units, styles], description: Mean units per style}
""")
            (package / "inventory.sql").write_text("-- Read checked items.\nSELECT item_id, units FROM refined_items")
            compiled = cli("semantic", "compile", "example")
            self.assertEqual(compiled["metrics"], 3)
            self.assertTrue((root / compiled["folder"] / "mapping.ttl").is_file())
            self.assertEqual(cli("semantic", "measure", "example", "--metric", "average")["rows"], [[5]])
            self.assertEqual(
                cli(
                    "semantic",
                    "measure",
                    "example",
                    "--metric",
                    "units",
                    "--group-by",
                    "item_id",
                    "--filter",
                    "item_id=B",
                )["rows"],
                [["B", 7]],
            )
            with duckdb.connect(str(db)) as con:
                con.execute("insert into feed values ('C', 8)")
            self.assertTrue(cli("status", "items")["changed"])
            self.assertEqual(cli("status", "items")["report"]["row_count"], 2)
