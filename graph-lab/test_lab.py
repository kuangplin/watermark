import unittest
import lab


class LabTests(unittest.TestCase):
    def test_graph(self) -> None:
        self.assertTrue(lab.conforms)
        self.assertIn("order5002", lab.failure)
        triple = (lab.L.order5001, lab.L.placedBy, lab.L.customer101)
        self.assertNotIn(triple, lab.explicit)
        self.assertIn(triple, lab.graph)

    def test_verified(self) -> None:
        run = lab.answer("Online net revenue last week")
        self.assertEqual(
            run["steps"][-1]["groups"],
            {"Footwear": [146000, 160000], "Apparel": [128000, 140000], "Accessories": [87000, 100000]},
        )
        self.assertIn("wasGeneratedBy", str(run["steps"][4]["provenance"]))

    def test_duplicate_calendar(self) -> None:
        lab.db.execute("BEGIN")
        try:
            lab.db.execute("INSERT INTO calendar SELECT * FROM calendar LIMIT 1")
            result = lab.answer("Online net sales last week")
            self.assertEqual(result["state"], "Qualified")
            checks = result["steps"][4]["checks"]
            assert isinstance(checks, dict)
            self.assertFalse(checks["Reconciliation"])
        finally:
            lab.db.execute("ROLLBACK")
