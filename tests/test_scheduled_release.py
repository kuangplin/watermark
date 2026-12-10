"""A scheduled product runs only verified artifacts and the input pinned to the raw DAG."""

from __future__ import annotations

import json
import sqlite3
import typing
import unittest
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

import duckdb

from pipelines.common.release import (
    CATALOG,
    ROOT,
    capture,
    materialize,
    publish,
    run_product,
)


class ScheduledReleaseTests(unittest.TestCase):
    """Exercise release pinning across retries and source changes."""

    def setUp(self) -> None:
        """Prepare independent equipment authoring and scheduled data directories."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.example = root / "equipment"
        copytree(ROOT / "demo/equipment", self.example)
        self.contract = self.example / "contracts/equipment/contract.yaml"
        self.input = self.example / "input.csv"
        self.data = root / "data"
        self.data.mkdir()

    def capture(self) -> typing.Any:
        """Archive the fixture contract together with the selected input."""
        return capture(self.contract, self.example, self.input)

    def test_manifest_gate_rejects_weak_checks_and_wrong_scheduler(self) -> None:
        """Reject weakened manifest checks and incompatible scheduler settings before publishing a catalog."""
        release, source = self.capture()
        with self.assertRaisesRegex(ValueError, "DAG differs"):
            publish(self.data, "equipment_refined", release, source)
        check = self.example / "pipelines/refined/equipment/checks.sql"
        check.write_text("SELECT 1 WHERE FALSE;")
        with self.assertRaisesRegex(ValueError, "differs from approved contract"):
            self.capture()
        check.unlink()
        with self.assertRaisesRegex(ValueError, "Missing product definition"):
            self.capture()
        self.assertFalse((self.data / CATALOG).exists())

    def test_unsupported_release_version_cannot_be_published_or_materialized(self) -> None:
        """Refuse unknown package versions before creating a candidate or active release."""
        package, source = self.capture()
        retired = {**json.loads(package), "version": 3}
        with self.assertRaisesRegex(ValueError, "Unsupported scheduled product release"):
            publish(self.data, "equipment_raw", json.dumps(retired).encode(), source)
        with self.assertRaisesRegex(ValueError, "Unsupported scheduled product release"):
            materialize(self.data / "candidate", retired)
        self.assertFalse((self.data / CATALOG).exists())
        self.assertFalse((self.data / "candidate").exists())

    def test_corrupt_bound_contract_model_or_input_fails_before_raw_replay(self) -> None:
        """Check frozen contract, model and input integrity before replaying a bound raw stage."""
        release_id = publish(self.data, "equipment_raw", *self.capture())
        run_product(self.data, "equipment", "raw", "scheduled", 1)
        with sqlite3.connect(self.data / CATALOG) as con:
            manifest, contents = con.execute("SELECT manifest,input FROM releases").fetchone()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "release is immutable"):
                con.execute("UPDATE releases SET input=?", (b"invalid",))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "binding is immutable"):
                con.execute("DELETE FROM assignments")
            con.execute("DROP TRIGGER releases_immutable")
            for target in ("contracts/equipment/contract.yaml", "pipelines/refined/equipment/transform.sql", "input"):
                with self.subTest(target=target):
                    files = json.loads(manifest)
                    changed = contents
                    if target == "input":
                        changed += b"\n"
                    else:
                        files["files"][target] += " "
                    con.execute(
                        "UPDATE releases SET manifest=?,input=? WHERE id=?",
                        (json.dumps(files, sort_keys=True).encode(), changed, release_id),
                    )
                    con.commit()
                    with self.assertRaisesRegex(ValueError, "integrity check failed"):
                        run_product(self.data, "equipment", "raw", "scheduled", 2)
        with duckdb.connect(str(self.data / "products/warehouse.duckdb"), read_only=True) as db:
            self.assertEqual(db.execute("SELECT stage FROM watermark_state.stages").fetchall(), [("raw",)])

    def test_incorrect_candidate_cannot_replace_verified_active_release(self) -> None:
        """Keep the active release when verification fails and reject jobs lacking a verified binding."""
        expected = publish(self.data, "equipment_raw", *self.capture())
        model = self.example / "pipelines/refined/equipment/transform.sql"
        model.write_text(model.read_text().replace("MAX(temperature)", "MIN(temperature)"))
        with self.assertRaisesRegex(ValueError, "approved deliveries"):
            publish(self.data, "equipment_raw", *self.capture())
        self.assertEqual(run_product(self.data, "equipment", "raw", "new-run", 1)["release_id"], expected)
        with self.assertRaisesRegex(ValueError, "No verified release binding"):
            run_product(self.data, "equipment", "raw", "unbound", 2)
