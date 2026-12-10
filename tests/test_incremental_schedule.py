"""The scheduled product uses a live source only during its raw capture."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pipelines.common.release import ROOT, capture, materialize


class IncrementalScheduleTests(unittest.TestCase):
    """Check live versus pinned inputs across scheduled stages."""

    def test_fixed_input_release_requires_input_file(self) -> None:
        """Require an input file when capturing an immutable scheduled package."""
        example = ROOT / "demo/equipment"
        with self.assertRaisesRegex(ValueError, "requires an input file"):
            capture(example / "contracts/equipment/contract.yaml", example, None)

    def test_immutable_product_cannot_claim_live_source_binding(self) -> None:
        """Reject a package that declares live capture for an immutable product."""
        example = ROOT / "demo/equipment"
        manifest, _ = capture(example / "contracts/equipment/contract.yaml", example, example / "input.csv")
        package = {**json.loads(manifest), "input_mode": "sqlite_outbox"}
        with TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, "input mode"):
            materialize(Path(temp), package)

    def test_new_hour_reads_changed_source_and_retry_preserves_original_batch(self) -> None:
        """Bind retries to frozen source rows and let the next scheduled hour capture fresh changes."""
        import sqlite3
        import duckdb
        from demo.store_returns.setup import bootstrap
        from pipelines.common.release import product_paths, run_product

        with TemporaryDirectory() as temp:
            data = Path(temp)
            bootstrap(data, ROOT / "demo/store_returns")
            source = data / "sources/store_returns.sqlite"
            first = run_product(data, "store_returns", "raw", "hour-1", 1)
            with sqlite3.connect(source) as store:
                store.execute("INSERT INTO return_headers VALUES ('Test Store', 400)")
                store.execute("INSERT INTO return_lines VALUES ('Test Store',400,1,'washer',9,1,100)")
            self.assertEqual(run_product(data, "store_returns", "raw", "hour-1", 2), first)
            for stage in ("trusted", "refined"):
                run_product(data, "store_returns", stage, "watermark__" + first["delivery"], 1, first)
            _, database = product_paths(data)
            query = "SELECT total_units FROM refined_store_returns WHERE store='Test Store'"
            with duckdb.connect(str(database), read_only=True) as warehouse:
                self.assertEqual(warehouse.execute(query).fetchall(), [])
            second = run_product(data, "store_returns", "raw", "hour-2", 1)
            self.assertEqual(first["release_id"], second["release_id"])
            for stage in ("trusted", "refined"):
                run_product(data, "store_returns", stage, "watermark__" + second["delivery"], 1, second)
            with duckdb.connect(str(database), read_only=True) as warehouse:
                self.assertEqual(warehouse.execute(query).fetchall(), [(9,)])
