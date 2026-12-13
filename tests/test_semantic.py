"""Exercise semantic contracts, query compilation and graph integrity without external services."""

import argparse
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from adapters.ontop import ontop
from harness.metadata import parse_yaml
from watermark_project import registry, semantic


class SemanticTests(unittest.TestCase):
    """Keep these small fixtures suitable for the staged Git snapshot."""

    def setUp(self) -> None:
        """Start with the same semantic template used by the project launcher."""
        self.spec = parse_yaml(semantic.TEMPLATE.replace("SOURCE", "returns"))
        columns = dict(store="VARCHAR", product="VARCHAR", total_units="BIGINT")
        metadata = {key: dict(pii_basis="reviewed_non_identifying") for key in columns}
        self.contract: dict = dict(
            id="returns", columns={}, output=dict(columns=columns, key=["store", "product"], column_metadata=metadata)
        )

    def test_contract(self) -> None:
        """Require a reviewed measure, an exact key and known snapshot semantics."""
        semantic.check(self.spec, self.contract)
        changes: list[dict] = [
            dict(owner=""),
            dict(unit=""),
            dict(time="all"),
            dict(dimensions=["store"]),
            dict(concepts={"unknown": "store"}),
            dict(column="wrong"),
            dict(source="other"),
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                semantic.check({**self.spec, **change}, self.contract)
        self.contract["output"]["column_metadata"].clear()
        with self.assertRaisesRegex(ValueError, "non-PII"):
            semantic.check(self.spec, self.contract)

    def test_examples(self) -> None:
        """Exercise real DuckDB totals, filter binding and rejection names."""
        cases = self.spec["examples"]["cases"]
        cases.extend(
            [
                {"filter": "store=Bob's", "expected": [[None]]},
                {"group_by": "store,store", "reject": "Duplicate dimension"},
                {"filter": "store", "reject": "Expected dimension=value"},
                {"group_by": 1, "reject": "Expected string group and filter"},
            ]
        )
        self.assertEqual(semantic.verify(self.spec), len(cases))
        for invalid in [
            [],
            [{}],
            [{"expected": [[41]]}],
            [{"group_by": "customer", "reject": "wrong"}],
            [{"group_by": "customer", "reject": "unsupported_dimension"}],
        ]:
            self.spec["examples"]["cases"] = invalid
            with self.subTest(cases=invalid), self.assertRaises(ValueError):
                semantic.verify(self.spec)
        self.spec["examples"] = {"rows": [["short"]], "cases": [{}]}
        with self.assertRaisesRegex(ValueError, "complete fixture"):
            semantic.verify(self.spec)

    def test_graph_and_registry(self) -> None:
        """Check mapping grain, inferred impact and tamper detection on disk."""
        files = semantic.artifacts("refunds", self.spec)
        self.assertIn("refined_returns", files["mapping.ttl"])
        self.assertIn("{store}/{product}", files["mapping.ttl"])
        binding = dict(spec=self.spec, artifacts=files, run="one", release_id="first", physical_owner="ops", checks=5)
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            registry.publish(root, registry.load(root), {"refunds": binding}, "deploy")
            impact = argparse.Namespace(action="impact", name="returns", concept=False)
            self.assertEqual(semantic.execute(root, root, impact, 10)["affected"], ["refunds"])
            impact.concept = True
            impact.name = "store"
            self.assertEqual(semantic.execute(root, root, impact, 10)["affected"], [])
            with self.assertRaisesRegex(ValueError, "Unknown revision"):
                semantic.execute(
                    root, root, argparse.Namespace(action="rollback", name="refunds", revision="other"), 10
                )
            path = root / ".watermark/semantic/registry.json"
            state = json.loads(path.read_text())
            state["revision"] = "edited"
            path.write_text(json.dumps(state))
            with self.assertRaisesRegex(ValueError, "integrity"):
                registry.load(root)

    def test_publication_and_ontop(self) -> None:
        """Withhold expired reports and reject data changed during the virtual read."""
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            with self.assertRaisesRegex(ValueError, "nonnegative"):
                semantic.prepare(root, "refunds", self.spec, "key", False, -1)
            report = dict(run="one", committed_at="2020-01-01T00:00:00+00:00")
            binding = dict(spec=self.spec, release_id="key", run="one", max_age=1)
            args = argparse.Namespace(action="ontop", name="refunds")
            with (
                patch.object(semantic.operations, "active", return_value=("key", {})),
                patch.object(semantic.release, "validate_manifest", return_value=self.contract),
                patch.object(semantic.operations, "confirm", return_value=report),
            ):
                with self.assertRaisesRegex(ValueError, "Expired"):
                    semantic.confirmed(root, binding)
            with (
                patch.object(registry, "load", return_value=dict(products={"refunds": binding}, revision="first")),
                patch.object(semantic, "confirmed", return_value=report),
                patch.object(semantic, "ontop", return_value="rows"),
                patch.object(semantic.operations, "confirm", side_effect=[report, {}]),
            ):
                self.assertEqual(semantic.execute(root, root, args, 10)["csv"], "rows")
                with self.assertRaisesRegex(ValueError, "changed during"):
                    semantic.execute(root, root, args, 10)
                args.action = "query"
                args.metric = "other"
                with self.assertRaisesRegex(ValueError, "Unknown metric"):
                    semantic.execute(root, root, args, 10)
            with patch(
                "adapters.ontop.subprocess.run",
                side_effect=[subprocess.TimeoutExpired("ontop", 60), subprocess.CompletedProcess([], 1, "", "bad")],
            ):
                for error in ("timed out", "failed"):
                    with self.assertRaisesRegex(ValueError, error):
                        ontop(root / "data.duckdb", "refunds", self.spec, "")

    def test_ontop_shared_reader(self) -> None:
        """Require read-only JDBC and reject a zero exit without a result file."""

        def query(args: list[str], **options: object) -> subprocess.CompletedProcess:
            """Inspect exactly the properties the adapter passes to the external process."""
            self.assertIn("jdbc.property.duckdb.read_only=true", Path(args[args.index("-p") + 1]).read_text())
            Path(args[args.index("-o") + 1]).write_text("row,value\nA,2\n")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("adapters.ontop.subprocess.run", side_effect=query):
            self.assertEqual(ontop(Path("data.duckdb"), "refunds", self.spec, ""), "row,value\nA,2\n")
        with patch(
            "adapters.ontop.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "Could not set lock")
        ):
            with self.assertRaisesRegex(ValueError, "lock"):
                ontop(Path("data.duckdb"), "refunds", self.spec, "")

    def test_refresh_compatibility(self) -> None:
        """Allow new delivery bytes but hold a changed SQL model or missing active release."""
        with TemporaryDirectory() as folder:
            data = Path(folder).resolve()
            (data / semantic.release.CATALOG).touch()
            prior = dict(input_sha256="old", files={"transform.sql": "approved"})
            with (
                patch.object(semantic.operations, "active") as active,
                patch.object(semantic.release, "package", return_value=(json.dumps(prior), None)),
            ):
                active.return_value = ("", {})
                with self.assertRaisesRegex(ValueError, "No active physical release"):
                    semantic.operations.compatible_release(data, "returns", "before")
                active.return_value = ("after", dict(prior, input_sha256="new"))
                self.assertEqual(semantic.operations.compatible_release(data, "returns", "before"), "after")
                active.return_value = ("after", dict(prior, files={"transform.sql": "changed"}))
                with self.assertRaisesRegex(ValueError, "Physical model changed"):
                    semantic.operations.compatible_release(data, "returns", "before")

    def test_held_product(self) -> None:
        """Keep a failed product visible as held and ignore unrelated refreshes."""
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            binding = dict(spec=self.spec, follow=True, release_id="old", run="one")
            state = dict(products={"refunds": binding}, events=[], revision="rev")
            with (
                patch.object(registry, "load", return_value=state),
                patch.object(semantic.operations, "active", return_value=("new", {})),
            ):
                self.assertEqual(semantic.refresh(root, root, "sales")["updated"], [])
                result = semantic.catalog(root, root)
                self.assertIn("Physical release changed", result["products"]["refunds"]["status"])

    def test_legacy_integrity(self) -> None:
        """Never use a legacy binding after its content changes without its revision."""
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            active = root / ".watermark/semantic/refunds/active.json"
            active.parent.mkdir(parents=True)
            active.write_text(json.dumps(dict(binding={"spec": self.spec}, revision="invalid")))
            with self.assertRaisesRegex(ValueError, "binding integrity"):
                semantic.execute(root, root, argparse.Namespace(action="query", name="refunds"), 10)

    def test_shared_concept(self) -> None:
        """Only declared concept aliases connect metrics across products."""
        spec = dict(self.spec, concepts={"store": "location"})
        semantic.check(spec, self.contract)
        products = {
            name: dict(
                spec=spec, artifacts=semantic.artifacts(name, spec), run="one", release_id="key", physical_owner="ops"
            )
            for name in ("north", "south")
        }
        graph = registry.graph_for(products)
        self.assertEqual(len(graph["shared"]), 1)
        self.assertIn("dimension/location", graph["shared"][0][1])
        with self.assertRaisesRegex(ValueError, "SHACL"):
            semantic.artifacts("invalid", dict(spec, dimensions=[]))
