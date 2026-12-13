"""Prove the author workflow through the real launcher and release boundaries."""

import json
from datetime import datetime, timedelta
import os
import re
import sys
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pipelines.common import release
from watermark_project.__main__ import summary

ROOT = Path(__file__).resolve().parents[1]


def example(label):
    """Read the exact code block a new user copies from the guide."""
    guide = (ROOT / "ONBOARDING.md").read_text()
    block = re.search(rf"<!-- onboarding: {label} -->\s+```\w+\n(.*?)```", guide, re.DOTALL)
    if block is None:
        raise AssertionError(f"Missing onboarding example: {label}")
    return block.group(1)


class ProjectTests(unittest.TestCase):
    """Every test owns a separate project and never touches a running service."""

    def test_semantic_product(self):
        """Pin checked output, reject invalid dimensions and detect changed author definitions."""
        self.cli("create", "store_returns")
        base = ("semantic",)
        name = "returns_analytics"
        self.cli(*base, "create", name, "--from", "store_returns")
        self.cli(*base, "build", name)
        self.cli(*base, "verify", name)
        query = (*base, "query", name, "--metric", "returned_units", "--group-by", "store")
        self.cli(*query, fails=True)
        self.cli("run", "store_returns")
        self.cli(*base, "deploy", name)
        result = self.cli(*query)
        self.assertEqual(result["rows"], [["Downtown", 3], ["Uptown", 1]])
        self.assertEqual(self.cli(*query, "--filter", "product=kettle")["rows"], [["Downtown", 2], ["Uptown", 1]])
        self.assertEqual(self.cli(*query, "--filter", "product=' OR 1=1 --")["rows"], [])
        self.assertEqual(result["run"], self.cli("status", "store_returns")["report"]["run"])
        self.assertIn("dimension", self.cli(*query[:-1], "customer", fails=True))
        self.assertIn("snapshot", self.cli(*query[:-1], "snapshot_time", fails=True))
        self.assertTrue(self.cli(*base, "discover", name)["metrics"])
        path = self.root / "semantic" / name / "product.yaml"
        path.write_text(path.read_text().replace("total_units", "missing_units"))
        self.cli(*base, "verify", name, fails=True)
        self.assertEqual(self.cli(*query), result)
        self.cli("run", "store_returns")
        self.assertIn("snapshot changed", self.cli(*query, fails=True))

    def test_shared_catalog(self):
        """Follow confirmed runs, keep revisions and recover an earlier interpretation."""
        self.cli("create", "store_returns")
        self.cli("run", "store_returns")
        name = "returns_analytics"
        self.cli("semantic", "create", name, "--from", "store_returns")
        self.cli("semantic", "deploy", name, "--follow")
        before = self.cli("semantic", "catalog")
        self.assertTrue(before["triples"])
        self.cli("run", "store_returns")
        after = self.cli("semantic", "catalog")
        self.assertNotEqual(before["revision"], after["revision"])
        self.assertEqual(
            self.cli("semantic", "explain", name)["run"], self.cli("status", "store_returns")["report"]["run"]
        )
        self.assertEqual(len(self.cli("semantic", "history", name)["events"]), 2)
        self.cli("semantic", "rollback", name, "--revision", before["revision"])
        self.assertEqual(len(self.cli("semantic", "history", name)["events"]), 3)

        self.assertEqual(self.cli("semantic", "impact", "store_returns")["affected"], [name])
        self.assertIn("wm:impacts", str(after["triples"]))
        path = self.root / "semantic" / name / "product.yaml"
        path.write_text(path.read_text().replace("unit: units", "unit: dollars"))
        self.assertIn("Breaking", self.cli("semantic", "deploy", name, fails=True))
        self.assertEqual(self.cli("semantic", "explain", name)["definition"]["unit"], "units")
        self.cli("semantic", "deploy", name, "--follow", "--accept-breaking")
        self.cli("semantic", "rollback", name, "--revision", before["revision"])
        self.assertEqual(self.cli("semantic", "explain", name)["definition"]["unit"], "units")

    def test_semantic_watcher(self):
        """Expire an old snapshot, recover on a verified run and poll without republishing."""
        name = "returns_analytics"
        self.cli("create", "store_returns")
        self.cli("run", "store_returns")
        self.cli("semantic", "create", name, "--from", "store_returns")
        from watermark_project import registry, semantic

        self.cli("semantic", "deploy", name, "--follow", "--max-age", "600")
        binding = registry.load(self.root)["products"][name]
        data = self.root / ".watermark/local"
        # Anchor the clock to the actual report so slow CI runners can exercise both sides of expiry.
        committed = datetime.fromisoformat(semantic.confirmed(data, binding)["committed_at"])
        with patch.object(semantic, "datetime", wraps=datetime) as clock:
            clock.now.return_value = committed + timedelta(seconds=600)
            self.assertEqual(semantic.confirmed(data, binding)["run"], binding["run"])
            clock.now.return_value += timedelta(microseconds=1)
            with self.assertRaisesRegex(ValueError, "Expired"):
                semantic.confirmed(data, binding)
        self.cli("run", "store_returns")
        self.cli("semantic", "deploy", name, "--follow", "--max-age", "600")
        state = self.cli("semantic", "watch", "--cycles", "1")
        self.assertEqual(state["updated"], [])
        self.assertEqual(state["revision"], self.cli("semantic", "catalog")["revision"])
        self.assertEqual(self.cli("semantic", "impact", "store", "--concept")["affected"], [])

    def setUp(self):
        """Start with an empty directory, as a new author would."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.pipeline = self.root / "pipelines" / "sensors"

    def cli(self, *args, fails=False):
        """Check exit codes and ensure normal errors are actionable."""
        result = subprocess.run(
            [ROOT / "watermark", *args],
            cwd=self.root,
            text=True,
            capture_output=True,
            env=dict(os.environ, WATERMARK_PYTHON=sys.executable),
        )
        if fails:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def test_scaffold_is_safe_and_editable(self):
        """Refuse ambiguous files, escaping paths and silent overwrites."""
        self.cli("init")
        self.cli("create", "sensors")
        self.assertIn("[r1, north, 12]", (self.pipeline / "tests/examples.yaml").read_text())
        self.assertFalse((self.pipeline / "raw/dag.py").exists())
        self.cli("create", "sensors", fails=True)
        self.cli("create", "../outside", fails=True)
        definition = self.pipeline / "pipeline.yaml"
        original = definition.read_text()
        definition.write_text(original + "id: duplicate\n")
        self.assertIn("Duplicate", self.cli("build", "sensors", fails=True))
        definition.write_text(original)
        (self.pipeline / "trusted/checks/danger.sql").symlink_to(definition)
        self.assertIn("symlink", self.cli("build", "sensors", fails=True))

    def test_author_to_report_and_recovery(self):
        """Use two releases to check drift, real delivery, replay isolation and rollback."""
        created = self.cli("create", "sensors")
        self.assertIn(str(self.pipeline), summary("create", created))
        build = self.cli("build", "sensors")
        self.assertTrue(Path(build["workspace"], "pipelines/raw/sensors/dag.py").is_file())
        self.assertIn(build["workspace"], summary("build", build))
        verified = self.cli("verify", "sensors")
        self.assertTrue(verified["passed"])
        self.assertIn(str(len(verified["checks"])), summary("verify", verified))
        release_info = self.cli("deploy", "sensors")
        first = release_info["release_id"]
        self.assertIn(first, summary("deploy", release_info))
        self.assertIsNone(self.cli("status", "sensors")["report"])
        run = self.cli("run", "sensors")
        self.assertIn(run["raw_run"], summary("run", run))
        status = self.cli("status", "sensors")
        self.assertEqual(status["report"]["release_id"], first)
        run_uuid = status["report"]["run"]
        records = self.cli("logs", "sensors", "--run", run_uuid)
        self.assertTrue(records["events"])
        self.assertIn("refined", summary("logs", records))
        self.assertEqual(self.cli("logs", "sensors", "--run", run["delivery"])["events"], [])
        sql = self.pipeline / "refined/transform.sql"
        original = sql.read_text()
        sql.write_text("-- Broken.\nSELECT 1;\n")
        self.cli("deploy", "sensors", fails=True)
        status = self.cli("status", "sensors")
        self.assertEqual(status["active"], first)
        self.assertTrue(status["changed"])
        sql.write_text("-- Second version.\n" + original)
        second = self.cli("deploy", "sensors")["release_id"]
        self.assertNotEqual(second, first)
        self.cli("run", "sensors")
        replay = self.cli("backfill", "sensors", "--from", "1", "--to", "1")
        self.assertEqual(replay["reports"][0]["release_id"], first)
        self.assertEqual(self.cli("status", "sensors")["report"]["release_id"], second)
        self.assertEqual(self.cli("rollback", "sensors")["release_id"], first)
        status = self.cli("status", "sensors")
        self.assertEqual(status["active"], first)
        self.assertEqual(status["report"]["release_id"], second)

    def test_failed_dag_install_does_not_activate(self):
        """Simulate disk failure after the first file write."""
        product = ROOT / "demo/equipment"
        manifest, source = release.capture(
            product / "contracts/equipment/contract.yaml", product, product / "input.csv"
        )
        with patch.object(release, "verify_snapshot", return_value={"passed": True}):
            with patch.object(release, "install_product_dags", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    release.publish(self.root, "equipment_raw", manifest, source)
        self.assertEqual(release.current_releases(self.root), {})

    def test_promotion_requires_staging_read_and_explicit_authorization(self):
        """Reject missing approval, stale evidence, schema drift and snapshot overages."""
        self.cli("create", "sensors")
        plan = self.pipeline / "pipeline.yaml"
        definition = plan.read_text()
        plan.write_text(definition + "governance: {owner: facilities, criticality: P3}\nsla: {deadline_seconds: 900}\n")
        args = ("deploy", "sensors", "--env", "production")
        key = self.cli(*args, "--dry-run")["release_id"]
        self.assertIn("--approve", self.cli(*args, fails=True))
        self.assertIn("reviewed", self.cli(*args, "--approve", key, fails=True))
        self.cli("deploy", "sensors")
        plan.write_text(definition.replace("kind: csv", "kind: tsv"))
        self.assertIn("Incompatible", self.cli("deploy", "sensors", fails=True))
        plan.write_text(definition)
        config = self.root / "watermark.yaml"
        config.write_text(config.read_text().replace("67108864", "2"))
        self.assertIn("max_input_bytes", self.cli("deploy", "sensors", fails=True))

    def test_build_repairs_only_requested_sql(self):
        """Execute the worker through its public protocol and install only verified SQL."""
        self.cli("create", "sensors")
        model = self.pipeline / "refined/transform.sql"
        good = model.read_text()
        model.write_text(good.replace("MAX(", "MIN("))
        worker = self.root / "worker.py"
        response = {
            "action": "repair",
            "message": "Restore the peak",
            "edits": [{"model": "refined_sensors", "sql": good}],
        }
        worker.write_text(f"print({json.dumps(response)!r})\n")
        result = self.cli("build", "sensors", "--worker-command", json.dumps([sys.executable, str(worker)]))
        self.assertEqual(result["worker_turns"], 1)
        self.assertEqual(model.read_text(), good)

    def test_serve_requires_an_active_release(self):
        """A missing project cannot silently fall back to the Docker demos."""
        self.cli("init")
        self.assertIn("Deploy", self.cli("serve", fails=True))

    def test_first_run_from_onboarding(self):
        """Run the published commands without a shell and compare the actual rows with the guide."""
        from adapters.duckdb_analytics import connect

        results = []
        for line in example("first-run").splitlines():
            program, *args = line.split()
            self.assertEqual(program, "watermark")
            results.append(self.cli(*args))
        verified, status = results[-2:]
        self.assertEqual(verified["rows"], 2)
        self.assertEqual(verified["release_id"], status["active"])
        self.assertEqual(verified["run"], status["report"]["run"])
        with connect(self.root / ".watermark/local/products/warehouse.duckdb", read_only=True) as db:
            rows = db.execute("SELECT * FROM refined_sensors ORDER BY site").fetchall()
        self.assertEqual(rows, [("north", 2, 12), ("south", 1, -1)])

    def test_new_rule_and_named_rejection_require_no_framework_edits(self):
        """A team can add a check in its own folder and demand a measured rejection."""
        self.cli("create", "sensors")
        fixture = self.pipeline / "tests/rejections.yaml"
        fixture.write_text(example("rejection"))
        self.assertIn("site_required", self.cli("verify", "sensors", fails=True))
        rule = self.pipeline / "raw/checks/site_required.sql"
        rule.write_text(example("rule"))
        proof = self.cli("verify", "sensors")
        self.assertTrue(any("raw.site_required" in item for item in proof["checks"]))
        rule.unlink()
        self.assertFalse(self.cli("status", "sensors")["verified"])

    def test_staged_promotion_and_incremental_replay(self):
        """Prove the same approved, read-confirmed release crosses isolated local environments."""
        from demo.store_returns.seed import seed

        name = "store_returns"
        self.cli("create", name)
        env = self.root / ".watermark"
        for stage in ("staging", "production"):
            seed(env / stage / "sources/store_returns.sqlite")
        staging = ("--env", "staging")
        key = self.cli("deploy", name, *staging)["release_id"]
        promotion = ("deploy", name, "--env", "production", "--approve", key)
        self.assertIn("confirmed", self.cli(*promotion, fails=True))
        self.cli("run", name, *staging)
        proof = self.cli("verify", name, *staging)
        self.assertEqual(proof["release_id"], key)
        self.assertEqual(self.cli(*promotion)["release_id"], key)
        self.assertIsNone(self.cli("status", name, "--env", "production")["report"])
        report = self.cli("status", name, *staging)
        self.assertEqual(report["feed"]["confirmed_checkpoint"], 4)
        replay = self.cli("backfill", name, *staging, "--from", "1", "--to", "1")
        self.assertIn(key, summary("verify", proof))
        self.assertIn("Confirmed 4", summary("status", report))
        self.assertIn(replay["database"], summary("backfill", replay))
        self.assertEqual(replay["reports"][0]["rows"], 3)
        self.assertEqual(self.cli("status", name, *staging)["feed"], report["feed"])
        self.assertIsNone(self.cli("status", name)["active"])

    def test_partial_install_restores_old_dags_and_active_id(self):
        """A failed replacement leaves the previous scheduler files usable."""
        product = ROOT / "demo/equipment"
        body, source = release.capture(product / "contracts/equipment/contract.yaml", product, product / "input.csv")
        target = self.root / "airflow-dags/equipment_raw.py"

        def fail_after_write(data, manifest):
            """Imitate a disk fault on the second DAG."""
            target.write_text("incomplete")
            raise OSError("disk full")

        with patch.object(release, "verify_snapshot", return_value={"passed": True}):
            release.publish(self.root, "equipment_raw", body, source)
            original = target.read_text()
            altered = json.loads(body)
            altered["files"]["pipelines/refined/equipment/transform.sql"] += "\n"
            with patch.object(release, "install_product_dags", side_effect=fail_after_write):
                with self.assertRaises(OSError):
                    release.publish(self.root, "equipment_raw", json.dumps(altered).encode(), source)
        self.assertEqual(release.current_releases(self.root)["equipment_raw"], json.loads(body))
        self.assertEqual(target.read_text(), original)

    def test_terminal_summary_and_json_identify_the_same_release(self):
        """Give people an immediate answer while retaining complete scriptable receipts."""
        self.cli("create", "sensors")
        self.assertIsNone(self.cli("status", "sensors", "--json")["active"])

        state = self.cli("status", "sensors")
        self.assertIn("No active release", summary("status", state))
        state.update(active="b" * 64, report=dict(release_id="a" * 64, row_count=2))
        text = summary("status", state)
        self.assertIn("b" * 12, text)
        self.assertIn("a" * 12, text)
        state.update(report_error="A newer capture has no published report.", incidents=[{}])
        self.assertIn(state["report_error"], summary("status", state))
        self.assertIn("Open deadline incidents 1", summary("status", state))
        (self.pipeline / "pipeline.yaml").unlink()
        broken = self.cli("status", "sensors")
        self.assertIn(broken["author_error"], summary("status", broken))

    def test_outbox_names_are_owned_by_the_product(self):
        """Run an outbox with a different producer schema without editing the reader."""
        from contextlib import closing
        import sqlite3

        self.cli("create", "exchanges", "--template", "store_returns")
        source = self.root / ".watermark/local/sources/exchanges.sqlite"
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("ALTER TABLE return_feed_state RENAME TO exchange_state")
            db.execute("CREATE VIEW exchange_feed AS SELECT *, change_id AS sequence_no FROM return_changes")
        declaration = self.root / "pipelines/exchanges/pipeline.yaml"
        declaration.write_text(
            declaration.read_text()
            .replace("table: return_changes", "table: exchange_feed")
            .replace("  raw:\n", "  raw:\n    outbox: {state_table: exchange_state, cursor: sequence_no}\n")
        )
        self.cli("run", "exchanges")
        self.assertEqual(self.cli("status", "exchanges")["feed"]["confirmed_checkpoint"], 4)
        declaration.write_text(declaration.read_text().replace("exchange_state", "../unsafe"))
        self.assertIn("identifier", self.cli("build", "exchanges", fails=True))

    def test_broken_publication_is_never_ready(self):
        """Keep history accessible when the warehouse loses its publication marker."""
        from adapters.duckdb_analytics import connect

        self.cli("create", "sensors")
        run = self.cli("run", "sensors")
        with connect(Path(run["database"])) as db:
            db.execute("DELETE FROM pipeline_publications")
        state = self.cli("status", "sensors")
        self.assertIsNone(state["report"])
        self.assertIn("Unconfirmed", state["report_error"])
        self.assertEqual(state["latest"]["publication"], "unconfirmed")
        self.cli("verify", "sensors", "--env", "local", fails=True)
