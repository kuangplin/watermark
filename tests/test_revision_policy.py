"""Exercise correction order and ties across committed delivery boundaries."""

from __future__ import annotations

import ast
import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.duckdb_analytics import connect
from harness.contracts import validate
from harness.metadata import parse_yaml
from pipelines.common.errors import QualityError
from pipelines.common.product_layout import generated_files, layer_schema
from pipelines.common.product_runtime import run_stage


class RevisionPolicyTests(unittest.TestCase):
    """Check correction ordering and ambiguous revision ties during publication."""

    def setUp(self) -> None:
        """Define a versioned item contract with separate revision and clock fields."""
        self.cols = {"item": "VARCHAR", "rev": "BIGINT", "clock": "BIGINT", "units": "BIGINT"}
        self.contract = dict(
            version=2,
            id="items",
            intent="Current units per item",
            source={"kind": "csv"},
            columns=self.cols,
            key=["item"],
            corrections={"revision": "rev", "updated_at": "clock"},
            output={"columns": self.cols, "key": ["item"]},
            cases=[{"name": "empty", "deliveries": [[]], "expected": []}],
        )

    def test_hourly_raw_schedule_reaches_dag_and_metadata(self) -> None:
        """Propagate the raw hourly schedule while keeping trusted processing success-triggered."""
        schedule = {"cron": "0 * * * *", "timezone": "UTC"}
        files = generated_files(dict(self.contract, schedule=schedule))
        self.assertEqual(parse_yaml(files["pipelines/raw/items/layer.yaml"])["schedule"], schedule)
        dag = ast.parse(files["pipelines/raw/items/dag.py"])
        call = next(node for node in ast.walk(dag) if isinstance(node, ast.Call))
        self.assertEqual(ast.literal_eval(call.args[2]), schedule)
        self.assertEqual(parse_yaml(files["pipelines/trusted/items/layer.yaml"])["schedule"]["on"], "success")

    def test_policy_requires_distinct_nonkey_bigints(self) -> None:
        """Require separate, required integer fields for revision and update time outside the business key."""
        validate(self.contract)
        for column in ("rev", "item", "absent"):
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, "corrections"):
                validate(dict(self.contract, corrections={"revision": "rev", "updated_at": column}))
        with self.assertRaisesRegex(ValueError, "corrections"):
            validate(dict(self.contract, key=["rev"]))
        for stage in ("raw", "trusted"):
            schema = layer_schema(self.contract, stage, {})
            schema["clock"]["required"] = False
            with self.assertRaisesRegex(ValueError, "corrections"):
                layer_schema(self.contract, stage, {"schema": schema})

    def test_current_winners_and_conflicting_superseded_revision(self) -> None:
        """Publish the current winner and reject an ambiguous revision even after supersession."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            files = generated_files(self.contract)
            trusted = "pipelines/trusted/items/transform.sql"
            winner = (
                "SELECT * FROM raw_items QUALIFY row_number() OVER "
                "(PARTITION BY item ORDER BY rev DESC, clock DESC) = 1"
            )
            files[trusted] = winner
            files["pipelines/refined/items/transform.sql"] = "SELECT * FROM trusted_items"
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            source, db = root / "source.csv", root / "warehouse.duckdb"

            def stage(layer: typing.Any, delivery: typing.Any) -> typing.Any:
                """Execute the chosen layer under a fixed release identity."""
                return run_stage(root, self.contract, db, layer, delivery, "one", source)

            for delivery, rows in (("A", "x,1,99,20\ny,1,5,6\n"), ("B", "x,2,6,5\nx,2,8,7\nx,2,8,7\nx,1,100,9\n")):
                source.write_text("item,rev,clock,units\n" + rows)
                stage("raw", delivery)
                if delivery == "B":
                    (root / trusted).write_text(winner.replace("rev DESC", "rev ASC"))
                    with self.assertRaises(QualityError) as caught:
                        stage("trusted", delivery)
                    self.assertEqual(caught.exception.diagnostic["rule"], "trusted_identity")
                    (root / trusted).write_text(winner)
                stage("trusted", delivery)
                stage("refined", delivery)
            source.write_text("item,rev,clock,units\nx,1,99,888\n")
            stage("raw", "C")
            with self.assertRaises(QualityError) as caught:
                stage("trusted", "C")
            self.assertEqual(caught.exception.diagnostic["rule"], "key_conflict")
            self.assertEqual(caught.exception.diagnostic["actual"], 1)
            with connect(db) as con:
                expected = [("x", 2, 8, 7), ("y", 1, 5, 6)]
                for layer in ("trusted", "refined"):
                    self.assertEqual(con.execute(f"SELECT * FROM {layer}_items ORDER BY item").fetchall(), expected)
                self.assertEqual(con.execute("SELECT count(*) FROM pipeline_publications").fetchone(), (2,))
