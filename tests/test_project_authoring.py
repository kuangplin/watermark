"""Protect the contract, compiled revision and worker handoff seen by project authors."""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.metadata import parse_yaml, yaml_text
from watermark_project import operations, project


class AuthoringTests(unittest.TestCase):
    """Exercise real author files and isolate all generated state in one temporary project."""

    def setUp(self):
        """Create a fresh sensors project without opening the user's job store."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        state = patch.dict(os.environ, PIPE_STATE_DIR=str(self.root / "controller"))
        state.start()
        self.addCleanup(state.stop)
        project.initialize(self.root)
        project.scaffold(self.root, "sensors", "equipment")
        self.folder = self.root / "pipelines/sensors"
        self.definition = self.folder / "pipeline.yaml"

    def compile(self):
        """Compile the sensor files from disk after each edit."""
        return project.compile_plan(self.root, "sensors")

    def test_reordering_metadata_preserves_release_bytes(self):
        """Moving a description cannot invalidate a revision or change a release ID."""
        first = self.compile()
        before = operations.candidate(first, 1024)
        definition = parse_yaml(self.definition.read_text())
        definition["intent"] = definition.pop("intent")
        self.definition.write_text(yaml_text(definition))
        reordered = self.compile()
        self.assertEqual(reordered.workspace, first.workspace)
        self.assertEqual(operations.candidate(reordered, 1024), before)
        definition["intent"] = "Publish the maximum temperature at each site."
        self.definition.write_text(yaml_text(definition))
        self.assertNotEqual(self.compile().workspace, first.workspace)

    def test_cache_rejects_changed_meaning_column_order_and_sql(self):
        """Semantic contract checks still protect positional rows and executable queries."""
        plan = self.compile()
        original = plan.declaration.read_text()
        for field in ("intent", "columns", "output"):
            with self.subTest(field=field):
                changed = parse_yaml(original)
                if field == "intent":
                    changed["intent"] = "Compute a different metric."
                else:
                    scope = changed if field == "columns" else changed["output"]
                    scope["columns"] = dict(reversed(list(scope["columns"].items())))
                plan.declaration.write_text(yaml_text(changed))
                with self.assertRaises(ValueError):
                    self.compile()
        plan.declaration.write_text(original)
        sql = plan.workspace / "pipelines/refined/sensors/transform.sql"
        sql.write_text(sql.read_text().replace("MAX(", "MIN("))
        with self.assertRaisesRegex(ValueError, "differs from its revision"):
            self.compile()

    def test_discovery_and_invalid_project_options(self):
        """Find the enclosing project and reject misconfigured warehouse or byte limits."""
        nested = self.folder / "trusted"
        self.assertEqual(project.discover(nested, "build")[0], self.root)
        with self.assertRaisesRegex(ValueError, "already initialized"):
            project.discover(self.root, "init")
        marker = self.root / "watermark.yaml"
        for options in (
            {"warehouse": "warehouse2"},
            {"version": True},
            {"max_input_bytes": False},
            {"max_input_bytes": 0},
        ):
            with self.subTest(options=options):
                marker.write_text(yaml_text({**project.DEFAULTS, **options}))
                with self.assertRaises(ValueError):
                    project.discover(nested, "build")
        marker.unlink()
        with self.assertRaisesRegex(ValueError, "watermark init"):
            project.discover(nested, "build")

    def test_author_errors_are_reported_before_build(self):
        """Explain malformed folders, misplaced examples and incompatible input modes."""
        original = parse_yaml(self.definition.read_text())
        for change, message in (
            ({"id": "unrelated"}, "match its folder"),
            ({"input": ""}, "Specify input"),
            ({"input": "watched"}, "file_watch"),
            ({"input": "outbox"}, "SQLite"),
            ({"input": "../source.csv"}, "workspace-relative"),
            ({"stages": {"raw": {"outbox": {}}}}, "input: outbox"),
            ({"stages": {"raw": {"unexpected": True}}}, "unexpected"),
            ({"cases": []}, "tests/"),
        ):
            with self.subTest(change=change):
                self.definition.write_text(yaml_text({**original, **change}))
                with self.assertRaisesRegex(ValueError, message):
                    self.compile()
        self.definition.write_text(yaml_text(original))
        folder = self.folder / "trusted/checks"
        folder.rmdir()
        folder.write_text("misplaced check")
        with self.assertRaisesRegex(ValueError, "directory"):
            self.compile()

    def test_bad_or_stale_proof_is_never_current(self):
        """Treat missing, broken and unrelated receipts as unverified."""
        plan = self.compile()
        self.assertFalse(plan.verified())
        for content in (
            "{",
            "{}",
            "[]",
            '{"passed":true,"lineage":{"product_revision":"other"}}',
        ):
            with self.subTest(content=content):
                plan.proof.write_text(content)
                self.assertFalse(plan.verified())

    def test_worker_restarts_after_block_and_install_but_resumes_a_question(self):
        """Preserve a clarification while allowing a genuinely new attempt after a terminal result."""
        model = self.folder / "refined/transform.sql"
        good = model.read_text()
        bad = good.replace("MAX(", "MIN(")
        model.write_text(bad)
        worker = self.root / "worker.py"
        command = [sys.executable, str(worker)]
        plan = self.compile()
        worker.write_text('print(\'{"action":"blocked","message":"offline","edits":[]}\')\n')
        with self.assertRaisesRegex(ValueError, "blocked.*offline"):
            project.repair(self.root, plan, command, None)
        repair = {
            "action": "repair",
            "message": "Use the peak",
            "edits": [{"model": "refined_sensors", "sql": good}],
        }
        worker.write_text(
            "import json, sys\n"
            "answer = json.load(sys.stdin)['context']['approved_clarification']\n"
            "question = dict(action='needs_input', message='Which aggregate?', edits=[])\n"
            f"print(json.dumps({repair!r} if answer == 'peak' else question))\n"
        )
        with self.assertRaisesRegex(ValueError, "needs_input.*Which aggregate"):
            project.repair(self.root, plan, command, None)
        first = project.repair(self.root, plan, command, "peak")
        self.assertEqual(first["worker_turns"], 2)
        self.assertEqual(model.read_text(), good)
        model.write_text(bad)
        worker.write_text(f"print({json.dumps(repair)!r})\n")
        second = project.repair(self.root, self.compile(), command, None)
        self.assertNotEqual(first["job"], second["job"])
        self.assertEqual(model.read_text(), good)
        self.assertTrue(self.compile().verified())
