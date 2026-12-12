# controller

Start with `run` in [runner.py](runner.py). A job starts by testing the SQL already in the workspace. The worker only enters the loop after a failure.

## Follow a repair

Suppose the [equipment report](../docs/walkthrough.md) says north peaked at 13°C. The approved readings are both 12°C. Follow that one-degree error through the job.

| Step in `runner.py` | What happens | Where to look |
|---|---|---|
| `start` | Freeze the approved examples and save the starting SQL. | `approved/` and `snapshots/<hash>/` |
| `verify` | Run the [acceptance tests](../harness/acceptance.py). The expected peak is 12. The query returned 13. | `receipt-0.json` if this was the starting SQL |
| `edit` | Check that the failure belongs to this job and revision. Give the worker the failed query and its measured result. | [Worker request](agent.py) and [response format](../docs/worker.md) |
| `verify` again | Test the replacement against the same examples and random seed. A passing repair points back to the failure. | `previous_failure` in the passing receipt |
| `apply` | Check the receipt and workspace before writing changed SQL. | [Build result fields](../docs/operations.md) |

A worker can ask a question or return unchanged SQL. That uses a turn without creating a new query to verify. This is why `latest_failure` searches backward across turns. The [controller tests](../tests/test_controller_generic.py) exercise a question, a wrong answer, a repair and an interrupted installation.

For project builds with a worker, a pending question retains the job across commands. Repeat the command with `--answer TEXT`. After a block or installation, a new build can retry the same request while the controller preserves the old job. The lower-level workspace launcher continues to reuse an identical request. See the [authoring regressions](../tests/test_project_authoring.py).

The saved snapshot is authoritative. The worker's working directory is a copy for that turn. The verifier reads the snapshot directly. A build that passes immediately never needs the worker directory.

## Directory map

| Entry | Purpose |
|---|---|
| [__init__.py](__init__.py) | Coordinate approved worker edits, independent verification and product installation. |
| [agent.py](agent.py) | Build the provider-independent request for a model proposed SQL revision. |
| [jobs.py](jobs.py) | Persist build state and coordinate concurrent access to local jobs. |
| [runner.py](runner.py) | Drive resumable build jobs from pinned contract through verified installation. |
| [verifier.py](verifier.py) | Invoke the independent local verifier in the approved job bundle. |
