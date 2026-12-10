"""Prove the lineage receipt traces metadata without exposing SQL row literals."""

import unittest
from pathlib import Path

from harness.contracts import load_contract
from harness.lineage import build_lineage, query_lineage

ROOT = Path(__file__).resolve().parents[1]


class LineageTests(unittest.TestCase):
    """Check explicit physical origins, conservative row controls and revision binding."""

    def test_store_returns_distinguishes_value_and_row_controls(self) -> None:
        """Trace the aggregate and retain revision ordering on trusted outputs."""
        workspace = ROOT / "demo/store_returns"
        contract = load_contract(workspace, "store_returns")
        graph = build_lineage(workspace, contract)
        self.assertEqual(graph["version"], 1)
        self.assertEqual(graph["product"], "store_returns")
        self.assertEqual(len(graph["fingerprint"]), 64)
        refined = graph["layers"]["refined"]["columns"]["total_units"]
        self.assertEqual(refined["value"], [{"table": "trusted_store_returns", "column": "quantity"}])
        self.assertEqual(refined["status"], "resolved")
        trusted = graph["layers"]["trusted"]["columns"]["quantity"]
        self.assertIn({"table": "raw_store_returns", "column": "revision"}, trusted["row_control"])
        self.assertIn({"table": "raw_store_returns", "column": "updated_at"}, trusted["row_control"])

    def test_derived_alias_keeps_value_lineage_and_filter(self) -> None:
        """Follow qualified CTE aliases and keep filter columns outside value lineage."""
        sql = """
        WITH selected AS (SELECT amount AS x FROM source WHERE secret = 'not-an-exported-value')
        SELECT CAST(SUM(selected.x) AS BIGINT) AS total FROM selected
        """
        result = query_lineage(sql, {"source": {"amount": "BIGINT", "secret": "VARCHAR"}}, ["total"])
        self.assertEqual(result["columns"]["total"]["value"], [{"table": "source", "column": "amount"}])
        self.assertEqual(result["columns"]["total"]["row_control"], [{"table": "source", "column": "secret"}])
        self.assertNotIn("not-an-exported-value", repr(result))

    def test_invalid_projection_is_unknown_not_empty_resolved(self) -> None:
        """Avoid mislabeling an unresolvable dependency as a known constant."""
        result = query_lineage("SELECT missing AS value FROM source", {"source": {"id": "BIGINT"}}, ["value"])
        self.assertEqual(result["columns"]["value"]["status"], "unknown")
        self.assertEqual(result["columns"]["value"]["value"], [])
