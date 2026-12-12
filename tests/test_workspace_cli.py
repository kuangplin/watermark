"""Follow workspace commands from registration through installation and investigation."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cli
from controller import jobs, runner

DEMO = cli.APP / "demo/equipment"
CONTRACT = DEMO / "contracts/equipment/contract.yaml"


class WorkspaceCommandTests(unittest.TestCase):
    """Exercise the real argument parser, controller, verifier and JSON responses in isolation."""

    def setUp(self):
        """Keep the workspace and all job history private to this example."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.workspace = self.root / "workspace"
        state = patch.dict(os.environ, PIPE_STATE_DIR=str(self.root / "state"))
        state.start()
        self.addCleanup(state.stop)

    def command(self, *args, expected=0):
        """Collect the machine-readable result independently of repository-wide lint."""
        output = StringIO()
        with patch.object(sys, "argv", ["pipe", "--workspace", str(self.workspace), *map(str, args)]):
            with patch("harness.standards.framework_check", return_value=[]), redirect_stdout(output):
                self.assertEqual(cli.main(), expected, output.getvalue())
        return json.loads(output.getvalue())

    def test_register_and_check_before_installing_models(self):
        """Registration makes a contract discoverable while outstanding SQL still fails checks."""
        self.assertEqual(self.command("list")["pipelines"], [])
        created = self.command("create", "equipment", "--contract", CONTRACT)
        self.assertEqual(Path(created["contract"]).read_text(), CONTRACT.read_text())
        catalog = self.command("list", "--metadata")
        self.assertEqual(catalog["pipelines"], ["equipment"])
        self.assertIsNone(catalog["metadata"]["equipment"]["contains_pii"])
        check = self.command("check", expected=1)
        self.assertEqual(check["pipelines"], ["equipment"])
        self.assertFalse(check["passed"])
        self.assertTrue(check["diagnostics"])

    def test_resume_preserves_an_unfinished_job_without_inventing_delivery_evidence(self):
        """An interrupted launch can resume under the same ID before the first verifier receipt."""
        self.command("create", "equipment", "--contract", CONTRACT)
        with patch.object(runner, "spawn") as spawn:
            job = self.command("run", "equipment")["id"]
            resumed = self.command("resume", job)
        self.assertEqual(resumed["id"], job)
        self.assertEqual(resumed["status"], "verifying")
        self.assertEqual(spawn.call_count, 2)
        with self.assertRaisesRegex(ValueError, "No delivery journal"):
            self.command("runs", "equipment", "--job", job)
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            self.command("logs", "equipment", "--job", job, "--attempt", -1)
        with self.assertRaisesRegex(ValueError, "accepted job"):
            self.command("apply", job)

    def test_build_status_and_job_scoped_evidence(self):
        """Verify an existing model, then find the matching delivery and reject unrelated lookups."""
        shutil.copytree(DEMO, self.workspace)
        worker = json.dumps([sys.executable, "-c", "raise SystemExit('unexpected repair')"])
        with patch.object(runner, "spawn", runner.run):
            result = self.command("build", "equipment", "--contract", CONTRACT, "--worker-command", worker)
        job = result["job"]
        self.assertEqual(result["worker_turns"], 0)
        self.assertTrue(self.command("status", job)["installed"])
        self.assertEqual(self.command("apply", job)["changed"], [])
        runs = self.command("runs", "equipment", "--job", job)
        self.assertTrue(runs)
        delivery = runs[0]["run"]
        logs = self.command("logs", "equipment", "--job", job, "--attempt", 0, "--run", delivery)
        self.assertEqual({event["run"] for event in logs}, {delivery})
        with self.assertRaisesRegex(ValueError, "different pipeline"):
            self.command("runs", "other", "--job", job)
        with self.assertRaisesRegex(ValueError, "No pipeline journal"):
            self.command("logs", "equipment", "--job", job, "--attempt", 1)
        with self.assertRaisesRegex(ValueError, "Unknown pipeline delivery"):
            self.command("logs", "equipment", "--job", job, "--run", "missing")

    def test_wait_restarts_only_abandoned_jobs_and_stops_after_three_restarts(self):
        """A held worker lock protects an active build. An abandoned build has a finite retry budget."""
        job = self.root / "test-job"
        job.mkdir()
        running = {"status": "verifying"}
        with patch("cli.time") as clock, patch.object(runner, "spawn") as spawn:
            clock.monotonic.side_effect = range(0, 120, 6)
            with (
                jobs.lock(job / "worker.lock"),
                patch.object(jobs, "read", side_effect=[running, {"status": "blocked"}]),
            ):
                self.assertEqual(cli.wait_for_build(self.root, job.name)["status"], "blocked")
            spawn.assert_not_called()
            with patch.object(jobs, "read", return_value=running), self.assertRaisesRegex(RuntimeError, job.name):
                cli.wait_for_build(self.root, job.name)
            self.assertEqual(spawn.call_count, 3)
