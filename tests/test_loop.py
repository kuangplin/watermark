import json
import tempfile
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from controller import jobs, runner
from harness.acceptance import verify
from harness.pipeline import ROOT, load_queries


class PipelineTests(unittest.TestCase):
    def test_dependency_checker_resolves_ctes_but_prohibits_layer_bypass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            files = runner.candidate_files(ROOT)
            name = "pipelines/refined/daily_sales.sql"
            files[name] = "WITH t AS (SELECT * FROM trusted_sales) SELECT * FROM t"
            runner.save_files(path, files)
            load_queries(path)
            (path / name).write_text("WITH t AS (SELECT * FROM raw_sales) SELECT * FROM t")
            with self.assertRaisesRegex(ValueError, "expected.*trusted_sales"):
                load_queries(path)

    def test_known_bad_models_are_detected(self):
        mutations = [
            ("pipelines/trusted/sales.sql", runner.BROKEN, "missing"),
            ("pipelines/refined/daily_sales.sql",
             "SELECT min(store_id) AS store_id, business_date, count(*) AS sale_count, "
             "sum(amount_cents)+1 AS total_cents FROM trusted_sales GROUP BY business_date",
             "expected"),
            ("pipelines/publish/daily_sales.sql", "SELECT * FROM raw_sales", "reads"),
        ]
        for module, bad, reason in mutations:
            with self.subTest(module=module), tempfile.TemporaryDirectory() as tmp:
                files = runner.candidate_files(ROOT)
                files[module] = bad
                runner.save_files(Path(tmp), files)
                report = verify(Path(tmp), seed=10)
                self.assertFalse(report["passed"])
                self.assertIn(reason, report["error"])


class ControllerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def test_same_approval_is_idempotent(self):
        def launch():
            return runner.start(ROOT, self.state, False, 2, "test")
        one = launch()
        self.assertEqual(one, launch())
        runner.run(self.state, one)
        self.assertEqual(jobs.read(self.state, one)["status"], "accepted")
        self.assertTrue(json.loads((self.state / one / "receipt-0.json").read_text())["passed"])

    def test_worker_receives_pinned_procedure_and_publication_evidence(self):
        job_id = runner.start(ROOT, self.state, True, 2, "diagnostics")
        job = self.state / job_id
        real_run = subprocess.run
        prompts = []

        def record_prompt(command, *args, **kwargs):
            if command[0] != "codex":
                return real_run(command, *args, **kwargs)
            prompts.append(json.loads(kwargs["input"].decode().split("\n", 1)[1]))
            (job / "agent-response.json").write_text(json.dumps({
                "action": "blocked", "message": "Outside SQL edit scope", "edits": []}))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(subprocess, "run", side_effect=record_prompt):
            runner.run(self.state, job_id)
        self.assertEqual(jobs.read(self.state, job_id)["status"], "blocked")
        prompt, = prompts
        pinned = (job / "approved" / runner.agent.PROCEDURE).read_text()
        self.assertEqual(prompt["diagnostic_procedure"], pinned)
        failure = prompt["acceptance_failure"]
        self.assertEqual(failure["failed_stage"]["stage"], "trusted")
        self.assertEqual(failure["delivery_summary"]["publication"], "not_committed")

    def test_blocked_after_repair_budget(self):
        job = runner.start(ROOT, self.state, True, 1, "test")
        reply = {"action": "repair", "edits": [{"model": "trusted_sales", "sql": runner.BROKEN}]}
        with patch.object(runner.agent, "turn", return_value=reply):
            runner.run(self.state, job)
        result = jobs.read(self.state, job)
        self.assertEqual((result["status"], result["attempts"]), ("blocked", 1))
        self.assertIn("missing", result["detail"])

    def test_question_pauses_then_resumes_same_job(self):
        job = runner.start(ROOT, self.state, True, 2, "test")
        with patch.object(runner.agent, "turn", return_value={
            "action": "needs_input", "message": "Which receipt key?"
        }):
            runner.run(self.state, job)
        self.assertEqual(jobs.read(self.state, job)["status"], "needs_input")
        jobs.update(self.state, job, status="editing", answer="Use the approved store and sale key.")
        sql = (ROOT / "pipelines/trusted/sales.sql").read_text()
        with patch.object(runner.agent, "turn", return_value={
            "action": "repair", "edits": [{"model": "trusted_sales", "sql": sql}]
        }):
            runner.run(self.state, job)
        self.assertEqual(jobs.read(self.state, job)["status"], "accepted")
