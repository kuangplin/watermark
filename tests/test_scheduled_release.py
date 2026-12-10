import json
import os
from pathlib import Path
from shutil import copytree
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import duckdb

from environment.prepare import prepare
from environment.release import CATALOG, ROOT, capture, deliver, digest, publish


DAG = "pipeline_delivery"
PEAK_INPUT = b"reading_id,site,temperature\na,west,24\nb,west,18\n"


class ScheduledReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.example = root / "equipment"
        copytree(ROOT / "tests/fixtures/equipment_v1", self.example)
        (self.example / "input.csv").write_bytes(PEAK_INPUT)
        self.data = root / "data"
        self.data.mkdir()
        env = patch.dict(os.environ, {"PIPE_STATE_DIR": str(root / "state")})
        env.start()
        self.addCleanup(env.stop)

    def warehouse_rows(self, sql):
        with duckdb.connect(str(self.data / "warehouse.duckdb"), read_only=True) as con:
            return con.execute(sql).fetchall()

    def test_manifest_gate_rejects_weak_checks_and_wrong_scheduler(self):
        release, source = capture(self.example / "contract.yaml", self.example, self.example / "input.csv")
        files = json.loads(release)["files"]
        check = "pipelines/checks/equipment.sql"
        self.assertIn(check, files)
        with self.assertRaisesRegex(ValueError, "DAG differs"):
            publish(self.data, "another_scheduler", release, source)
        path = self.example / check
        path.write_text("SELECT 1 WHERE FALSE;")
        with self.assertRaisesRegex(ValueError, "differs from the approved contract"):
            capture(self.example / "contract.yaml", self.example, self.example / "input.csv")
        path.unlink()
        with self.assertRaisesRegex(ValueError, "Incomplete pipeline manifest bundle"):
            capture(self.example / "contract.yaml", self.example, self.example / "input.csv")
        self.assertFalse((self.data / CATALOG).exists())

    def test_workspace_edit_and_new_release_do_not_change_retry(self):
        original = prepare(self.data, self.example)
        editable = self.data / "workspace/pipelines/refined/equipment.sql"
        editable.write_text(editable.read_text().replace("MAX(temperature)", "MIN(temperature)"))
        # The ordinary working copy would report 18. Both scheduled attempts must report 24.
        first = deliver(self.data, DAG, "scheduled-a", 1)
        self.assertEqual(self.warehouse_rows("SELECT * FROM published_equipment"), [("west", 2, 24)])
        (self.example / "input.csv").write_bytes(b"reading_id,site,temperature\nc,west,38\n")
        replacement = prepare(self.data, self.example)
        self.assertNotEqual(original, replacement)
        retry = deliver(self.data, DAG, "scheduled-a", 2)
        self.assertEqual(first["release_id"], original)
        self.assertEqual(retry["release_id"], original)
        self.assertEqual(retry["input_sha256"], digest(PEAK_INPUT))
        self.assertEqual(self.warehouse_rows("SELECT * FROM published_equipment"), [("west", 2, 24)])
        incoming = deliver(self.data, DAG, "scheduled-b", 1)
        self.assertEqual(incoming["release_id"], replacement)
        self.assertEqual(self.warehouse_rows("SELECT * FROM published_equipment"), [("west", 3, 38)])
        # Retrying the earlier run even after the second release ran consumes only its original input.
        deliver(self.data, DAG, "scheduled-a", 3)
        self.assertEqual(self.warehouse_rows("SELECT count(*) FROM raw_equipment WHERE reading_id='c'"), [(1,)])

    def test_corrupt_bound_contract_model_or_input_cannot_even_land(self):
        prepare(self.data, self.example)
        first = deliver(self.data, DAG, "scheduled", 1)
        with sqlite3.connect(self.data / CATALOG) as con:
            manifest, contents = con.execute("SELECT manifest,input FROM releases").fetchone()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "release is immutable"):
                con.execute("UPDATE releases SET input=?", (b"invalid",))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "binding is immutable"):
                con.execute("DELETE FROM assignments")
            # Inject corruption below the catalog's ordinary immutability protection.
            con.execute("DROP TRIGGER releases_immutable")
            for target in ("contract", "model", "input"):
                with self.subTest(target=target):
                    files = json.loads(manifest)
                    changed = contents
                    if target == "input":
                        changed = contents + b"\n"
                    else:
                        path = "contracts/equipment/contract.yaml" if target == "contract" else "pipelines/refined/equipment.sql"
                        files["files"][path] += " "
                    con.execute("UPDATE releases SET manifest=?,input=? WHERE id=?",
                                (json.dumps(files, sort_keys=True).encode(), changed, first["release_id"]))
                    con.commit()
                    with self.assertRaisesRegex(ValueError, "integrity check failed"):
                        deliver(self.data, DAG, "scheduled", 2)
                    self.assertEqual(self.warehouse_rows("SELECT count(*) FROM landed_equipment"), [(1,)])
                    self.assertEqual(self.warehouse_rows("SELECT count(*) FROM pipeline_publications"), [(1,)])

    def test_incorrect_candidate_cannot_replace_verified_active_release(self):
        expected = prepare(self.data, self.example)
        model = self.example / "pipelines/refined/equipment.sql"
        model.write_text(model.read_text().replace("MAX(temperature)", "MIN(temperature)"))
        args = capture(self.example / "contract.yaml", self.example, self.example / "input.csv")
        with self.assertRaisesRegex(ValueError, "approved deliveries"):
            publish(self.data, DAG, *args)
        self.assertEqual(deliver(self.data, DAG, "new-run", 1)["release_id"], expected)

    def test_upgrade_keeps_legacy_input_and_requires_matching_bytes(self):
        input_hash = digest(PEAK_INPUT)
        old = {"pipeline": "equipment", "input": input_hash + ".csv", "sha256": input_hash}
        legacy = self.data / "release.json"
        legacy.write_text(json.dumps(old))
        saved = self.data / "inputs" / old["input"]
        saved.parent.mkdir()
        saved.write_bytes(PEAK_INPUT + b"\n")
        with self.assertRaisesRegex(ValueError, "Existing Watermark input"):
            prepare(self.data, self.example)
        self.assertFalse((self.data / CATALOG).exists())
        saved.write_bytes(PEAK_INPUT)
        expected = prepare(self.data, self.example)
        with self.assertRaisesRegex(ValueError, "No verified release binding"):
            deliver(self.data, DAG, "old-unpinned-run", 2)
        self.assertEqual(deliver(self.data, DAG, "first-upgraded", 1)["release_id"], expected)
        self.assertEqual(json.loads(legacy.read_text()), old)
        self.assertEqual(saved.read_bytes(), PEAK_INPUT)
