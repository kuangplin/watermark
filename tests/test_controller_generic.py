import json
import os
import subprocess
import sys
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from controller import jobs, runner
from harness.contracts import modules


class GenericControllerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        env = patch.dict(os.environ, PIPE_STATE_DIR=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.root = base / "workspace"
        self.state = jobs.directory(self.root)
        self.contract = {
            "version": 1, "id": "meters", "intent": "Publish the highest wattage per room.",
            "source": {"kind": "csv"}, "columns": {"id": "BIGINT", "room": "VARCHAR", "watts": "BIGINT"},
            "key": ["id"], "output": {"columns": {"room": "VARCHAR", "peak": "BIGINT"}, "key": ["room"]},
            "cases": [{"name": "separate rooms and a replay", "deliveries": [
                [[1, "a", 5], [2, "b", 11]], [[1, "a", 5], [3, "a", 3]]],
                "expected": [["a", 5], ["b", 11]]}],
        }
        self.sql = {
            "trusted_meters": "SELECT DISTINCT id, room, watts FROM raw_meters\n",
            "refined_meters": "SELECT room, MAX(watts) AS peak FROM trusted_meters GROUP BY room\n",
            "published_meters": "SELECT room, peak FROM refined_meters\n",
        }
        runner.save_files(self.root, {"contracts/meters/contract.json": json.dumps(self.contract),
                                      "contracts/other/contract.json": "{}"})

    def start(self):
        return runner.start(self.root, self.state, "meters", 3, "owner-approved")

    def test_new_pipeline_generation_independent_receipt_and_guarded_apply(self):
        job_id = self.start()
        self.assertEqual(self.start(), job_id)
        job = self.state / job_id
        self.assertFalse((job / "approved/contracts/other").exists())
        real_run = subprocess.run
        prompts = []

        def codex(command, *args, **kwargs):
            if command[0] != "codex":
                return real_run(command, *args, **kwargs)
            prompts.append(json.loads(kwargs["input"].decode().split("\n", 1)[1]))
            self.assertIn("read-only", command)
            reply = {"action": "repair", "message": "Generate the approved queries.",
                     "edits": [{"model": model, "sql": sql} for model, sql in self.sql.items()]}
            (job / "agent-response.json").write_text(json.dumps(reply))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(subprocess, "run", side_effect=codex):
            runner.run(self.state, job_id)
        row = jobs.read(self.state, job_id)
        self.assertEqual(row["status"], "accepted", row["detail"])
        prompt, = prompts
        self.assertEqual(prompt["candidate"], {})
        self.assertEqual(prompt["contract"], self.contract)
        self.assertEqual(prompt["acceptance_failure"]["missing_modules"], sorted(modules(self.contract).values()))
        self.assertEqual(prompt["diagnostic_procedure"], (job / "approved" / runner.agent.PROCEDURE).read_text())
        receipt = json.loads((job / "receipt-1.json").read_text())
        self.assertTrue(receipt["passed"])
        self.assertEqual(receipt["candidate"], row["candidate_hash"])
        self.assertEqual(runner.candidate_files(self.root, self.contract), {})

        first = self.root / modules(self.contract)["trusted_meters"]
        runner.save_files(self.root, {str(first.relative_to(self.root)): "-- my intervening edit"})
        with self.assertRaisesRegex(ValueError, "changed since job launch"):
            runner.apply(self.root, self.state, job_id)
        self.assertEqual(first.read_text(), "-- my intervening edit")
        first.unlink()

        # If a writer is interrupted after one replacement, readers wait for a complete revision.
        original_atomic = jobs.atomic

        def interrupt_on_refined(path, text):
            if path == self.root / modules(self.contract)["refined_meters"]:
                raise OSError("simulated interrupted installation")
            original_atomic(path, text)

        with patch.object(jobs, "atomic", side_effect=interrupt_on_refined):
            with self.assertRaisesRegex(OSError, "interrupted installation"):
                runner.apply(self.root, self.state, job_id)
        self.assertEqual(first.read_text(), self.sql["trusted_meters"])
        with self.assertRaisesRegex(ValueError, "Finish with ./pipe apply"):
            with jobs.workspace_lock(self.root):
                self.fail("Interrupted installations cannot be read as complete revisions")

        # Even a contract edit during recovery must leave the workspace usable.
        contract_path = self.root / "contracts/meters/contract.json"
        original_contract = contract_path.read_bytes()
        contract_path.write_bytes(original_contract + b"\n")
        with self.assertRaisesRegex(ValueError, "Approved contract or application changed"):
            runner.apply(self.root, self.state, job_id)
        with jobs.workspace_lock(self.root):
            self.assertFalse(first.exists())
            self.assertEqual(contract_path.read_bytes(), original_contract + b"\n")
        contract_path.write_bytes(original_contract)
        runner.apply(self.root, self.state, job_id)
        runner.apply(self.root, self.state, job_id)
        for model, path in modules(self.contract).items():
            self.assertEqual((self.root / path).read_text(), self.sql[model])
        self.assertEqual((self.root / "contracts/other/contract.json").read_text(), "{}")

        (job / "receipt-1.json").write_text(json.dumps(dict(receipt, candidate="modified")))
        with self.assertRaisesRegex(ValueError, "receipt does not match"):
            runner.apply(self.root, self.state, job_id)

    def test_clarification_recovers_failed_receipt_and_restricts_edits(self):
        job_id = self.start()
        question = Mock(return_value={"action": "needs_input", "message": "Which rooms?", "edits": []})
        runner.run(self.state, job_id, generate=question)
        row = jobs.read(self.state, job_id)
        self.assertEqual(row["status"], "needs_input", row["detail"])
        with patch.object(runner, "spawn") as spawn:
            runner.resume(self.state, job_id, "All rooms as approved.")
            spawn.assert_called_once_with(self.state, job_id)
        turn = Mock(return_value={"action": "repair", "message": "edit", "edits": [{"model": "../other", "sql": "SELECT 1"}]})
        runner.run(self.state, job_id, generate=turn)
        context = turn.call_args.args[1]
        self.assertEqual(context["approved_clarification"], "All rooms as approved.")
        self.assertFalse(context["acceptance_failure"]["passed"])
        self.assertEqual(jobs.read(self.state, job_id)["status"], "blocked")
        with self.assertRaisesRegex(ValueError, "accepted"):
            runner.apply(self.root, self.state, job_id)

    def test_selected_command_resumes_and_its_wrong_sql_fails_independent_verification(self):
        program = self.root / "custom worker.py"
        models = self.root / "example responses.json"
        models.write_text(json.dumps(self.sql))
        program.write_text("""
import json
import sys
from pathlib import Path
request = json.load(sys.stdin)
assert (request["version"], request["task"]) == (1, "generate_sql")
context = request["context"]
assert context["contract"]["id"] == "meters"
assert sys.argv[2] == "--use-custom-worker"
if not context["approved_clarification"]:
    reply = dict(action="needs_input", message="Include all rooms?", edits=[])
else:
    sql = json.loads(Path(sys.argv[1]).read_text())
    if not context["candidate"]:
        sql["refined_meters"] = sql["refined_meters"].replace("MAX", "MIN")
    else:
        assert context["acceptance_failure"]["passed"] is False
    reply = dict(action="repair", message="Produce the intended aggregation.",
                 edits=[dict(model=model, sql=query) for model, query in sql.items()])
print(json.dumps(reply))
""")
        command = [sys.executable, str(program), str(models), "--use-custom-worker"]
        job_id = runner.start(self.root, self.state, "meters", 3, "owner-approved", command)
        self.assertNotEqual(self.start(), job_id)
        self.assertEqual(job_id, runner.start(self.root, self.state, "meters", 3, "owner-approved", command))
        runner.run(self.state, job_id)
        row = jobs.read(self.state, job_id)
        self.assertEqual(row["status"], "needs_input", row["detail"])
        self.assertEqual(row["worker_command"], command)
        runner.resume(self.state, job_id, "Yes, as in the examples.")
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            row = jobs.read(self.state, job_id)
            if row["status"] in ("accepted", "blocked", "needs_input"):
                break
            time.sleep(0.05)
        self.assertEqual(row["status"], "accepted", row["detail"])
        failed = json.loads((self.state / job_id / "receipt-2.json").read_text())
        self.assertFalse(failed["passed"])
        self.assertIn("expected", failed["error"])
        self.assertNotEqual(failed["candidate"], row["candidate_hash"])

    def test_verifier_transport_cannot_claim_success_with_a_failing_exit_code(self):
        job_id = self.start()
        checker = Mock(return_value=subprocess.CompletedProcess([], 1, '{"passed":true}', ""))
        runner.run(self.state, job_id, verify_candidate=checker)
        checker.assert_called_once()
        self.assertEqual(jobs.read(self.state, job_id)["detail"], "RuntimeError: Invalid verifier result")
        self.assertFalse((self.state / job_id / "receipt-0.json").exists())

    def test_modified_pin_blocks_worker(self):
        job_id = self.start()
        (self.state / job_id / "approved/.sqlfluff").write_text("")
        runner.run(self.state, job_id)
        row = jobs.read(self.state, job_id)
        self.assertEqual(row["status"], "blocked")
        self.assertIn("bundle changed", row["detail"])
