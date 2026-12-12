"""Drive resumable build jobs from pinned contract through verified installation."""

from collections.abc import Callable, Mapping
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from threading import Thread
from typing import Any, Optional

from adapters import codex_worker, command_worker
from controller import agent, jobs, verifier
from pipelines.common.file_map import guides
from harness.contracts import contract_path, load_contract, modules
from pipelines.common.product_layout import read_files
from harness.pipeline import model_guidance
from harness.telemetry import read_events, summaries

APP = Path(__file__).resolve().parents[1]


def file_at(root: Path, name: str) -> Path:
    """Resolve a bundle path and reject unexpected symlinks."""
    path = root / name
    if path.resolve() != root.resolve() / name:
        raise ValueError(f"Unexpected symlink in pipeline file path: {name}")
    return path


def source_text(path: Path) -> str:
    """Decode fingerprinted source bytes without newline translation."""
    return path.read_bytes().decode("utf-8")


def bundle(root, name):
    """Pin executable implementation from this installation and one approved contract."""
    relative = str(contract_path(root, name).relative_to(root))
    files = {relative: source_text(file_at(root, relative)), agent.PROCEDURE: source_text(APP / agent.PROCEDURE)}
    contract = load_contract(root, name)
    files.update(read_files(root, contract, require_models=False))
    for name in (".sqlfluff", "requirements.txt"):
        files[name] = source_text(APP / name)
    for folder in ("adapters", "harness", "controller", "pipelines/common"):
        for path in (APP / folder).rglob("*.py"):
            files[str(path.relative_to(APP))] = source_text(path)
    return files


def check_bundle(job, row):
    """Verify the frozen job bundle against its stored digest."""
    approved = job / "approved"
    contents = {
        str(path.relative_to(approved)): source_text(path)
        for path in approved.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    if jobs.digest(contents) != row["trusted_hash"]:
        raise ValueError("Approved local bundle changed")


def candidate_files(root, contract):
    """Read existing worker-owned models from the candidate tree."""
    contents = {}
    for name in modules(contract).values():
        path = file_at(root, name)
        if path.exists():
            contents[name] = source_text(path)
    return contents


def save_files(root, files):
    """Write each named bundle file beneath its designated root."""
    root.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        path = file_at(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        jobs.atomic(path, content)


def start(root, directory, name, budget, request, worker_command=None, *, retry_terminal=False):
    """Pin the baseline. Project retries can start fresh once a job is blocked or installed."""
    if worker_command is not None:
        worker_command = command_worker.resolve(worker_command)
    if budget < 1:
        raise ValueError("Budget must allow at least one model turn")
    with jobs.workspace_lock(root), jobs.lock(directory / "launch.lock"), jobs.database(directory) as con:
        contract = load_contract(root, name)
        trusted, candidate = bundle(root, name), candidate_files(root, contract)
        trust_hash, code_hash = jobs.digest(trusted), jobs.digest(candidate)
        workspace = str(root.resolve())
        request_fields = dict(pipeline=name, workspace=workspace, request=request, budget=budget)
        key = jobs.digest(dict(**request_fields, trusted=trust_hash, code=code_hash, worker_command=worker_command))
        existing = con.execute("SELECT id,status,installed FROM jobs WHERE launch_key=?", (key,)).fetchone()
        if existing:
            if not retry_terminal or not (existing["installed"] or existing["status"] == "blocked"):
                return existing["id"]
            # Retain the history and free this request key in the same transaction as the new job.
            con.execute("UPDATE jobs SET launch_key='retired:' || id WHERE id=?", (existing["id"],))
        job_id = uuid.uuid4().hex[:16]
        job = directory / job_id
        save_files(job / "approved", trusted)
        save_files(job / "snapshots" / code_hash, candidate)
        command = json.dumps(worker_command) if worker_command else None
        con.execute(
            """INSERT INTO jobs
            (id, launch_key, status, detail, attempts, budget, answer, candidate_hash,
             trusted_hash, pipeline, baseline_hash, workspace, worker_command)
            VALUES (?,?,'verifying','',0,?,'',?,?,?,?,?,?)""",
            (job_id, key, budget, code_hash, trust_hash, name, code_hash, workspace, command),
        )
    return job_id


def spawn(directory, job_id):
    """Launch the pinned controller for a runnable job."""
    row = jobs.read(directory, job_id)
    if row["status"] in {"accepted", "blocked", "needs_input"}:
        return
    job = directory / job_id
    check_bundle(job, row)
    with (job / "controller.log").open("ab") as log:
        worker = subprocess.Popen(
            [sys.executable, "-B", "-m", "controller.runner", str(directory.resolve()), job_id],
            cwd=job / "approved",
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    Thread(target=worker.wait, daemon=True).start()


def resume(directory, job_id, answer=None):
    """Record any required clarification before relaunching the job."""
    row = jobs.read(directory, job_id)
    if row["status"] == "needs_input":
        jobs.record_answer(directory, job_id, answer)
    elif answer is not None:
        raise ValueError("Supply an answer only for a pending question")
    elif row["status"] == "blocked":
        raise ValueError("Blocked job is terminal. Start a new --request after fixing the cause.")
    spawn(directory, job_id)


def snapshot_files(job, revision, contract):
    """Read a candidate snapshot and verify its revision digest."""
    candidate = candidate_files(job / "snapshots" / revision, contract)
    if jobs.digest(candidate) != revision:
        raise ValueError("Candidate snapshot changed")
    return candidate


def verify(job, row, contract, candidate, verify_candidate):
    """Run independent acceptance against the current immutable candidate."""
    revision = row["candidate_hash"]
    snapshot = job / "snapshots" / revision
    journal = job / f"pipeline-{row['attempts']}.sqlite"
    env = dict(
        os.environ,
        PIPE_TRACE_DB=str(journal),
        PIPE_TRACE_JOB=row["id"],
        PIPE_TRACE_ATTEMPT=str(row["attempts"]),
        PYTHONDONTWRITEBYTECODE="1",
    )
    proc = verify_candidate(job / "approved", row["pipeline"], snapshot, env)
    if proc.returncode not in (0, 1) or not proc.stdout.strip():
        raise RuntimeError(proc.stderr[-1000:] or "Verifier terminated")
    report = json.loads(proc.stdout)
    if type(report.get("passed")) is not bool or (proc.returncode == 0) != report["passed"]:
        raise RuntimeError("Invalid verifier result")
    missing = sorted(set(modules(contract).values()) - candidate.keys())
    if missing:
        if report["passed"]:
            raise RuntimeError("Verifier accepted an incomplete candidate")
        report["missing_modules"] = missing
    if not report["passed"] and report.get("failed_delivery"):
        events = read_events(journal, report["failed_delivery"])
        report["delivery_summary"] = next(iter(summaries(events)), None)
        report["failed_stage"] = next((e for e in events if e["event"] == "stage_failed"), None)
    report.update(
        candidate=revision,
        **jobs.receipt_identity(row, row["attempts"]),
        snapshot=str(snapshot),
        pipeline_journal=str(journal),
    )
    if report["passed"] and row["attempts"]:
        baseline = latest_failure(job, row, row["attempts"] - 1)
        if baseline.get("seed") != report.get("seed"):
            raise ValueError("Prior failure receipt does not match this verification")
        snapshot_files(job, baseline["candidate"], contract)
        report["previous_failure"] = {key: baseline.get(key) for key in ("attempt", "candidate", "failed")}
    receipt = json.dumps(report)
    jobs.atomic(job / f"receipt-{row['attempts']}.json", receipt)
    return report["passed"], receipt


def latest_failure(job: Path, row: dict[str, Any], last_attempt: int) -> dict[str, Any]:
    """Find the last verified failure. Questions and unchanged SQL consume turns without receipts."""
    for attempt in range(last_attempt, -1, -1):
        path = job / f"receipt-{attempt}.json"
        if not path.is_file():
            continue
        report = json.loads(path.read_text())
        expected = jobs.receipt_identity(row, attempt)
        if report.get("passed") is not False or any(report.get(k) != v for k, v in expected.items()):
            raise ValueError("Prior failure receipt does not match this job")
        return report
    raise ValueError("Missing prior failure receipt")


def edit(directory, job, row, contract, candidate, generate):
    """Apply a validated worker response and advance the job state."""
    failure = latest_failure(job, row, row["attempts"])
    if failure["candidate"] != row["candidate_hash"]:
        raise ValueError("No verifier failure for this candidate")
    if row["attempts"] >= row["budget"]:
        jobs.update(
            directory, row["id"], status="blocked", detail="Model turn budget exhausted. " + json.dumps(failure)
        )
        return
    # Reserve the turn before invoking the worker so interruption cannot bypass its budget.
    jobs.update(directory, row["id"], attempts=row["attempts"] + 1)
    context = agent.generation_request(job, contract, candidate, failure, row["answer"], model_guidance())
    # A worker can read the SQL from its request or its current directory.
    # Populate both from the same verified snapshot, including on resumed turns.
    save_files(job / "candidate", candidate)
    response = agent.validate_response(generate(job, context))
    action = response["action"]
    if action in {"needs_input", "blocked"}:
        jobs.update(directory, row["id"], status=action, detail=response["message"])
        return
    allowed = modules(contract)
    edits = {}
    for change in response["edits"]:
        model, sql = change["model"], change["sql"]
        if model not in allowed or allowed[model] in edits or not isinstance(sql, str) or not sql.strip():
            raise ValueError("Invalid or duplicate SQL model replacement")
        edits[allowed[model]] = sql
    candidate.update(edits)
    revision = jobs.digest(candidate)
    if revision == row["candidate_hash"]:
        # Keep the original red evidence for the next bounded repair turn.
        return
    save_files(job / "snapshots" / revision, candidate)
    jobs.update(directory, row["id"], status="verifying", candidate_hash=revision)


def run(
    directory: Path,
    job_id: str,
    *,
    generate: Optional[agent.Generator] = None,
    verify_candidate: Callable[[Path, str, Path, Mapping[str, str]], subprocess.CompletedProcess[str]] = verifier.check,
) -> None:
    """Advance the job through verification and repair under its lock."""
    job = (directory / job_id).resolve()
    with jobs.lock(job / "worker.lock", wait=False):
        while True:
            row = jobs.read(directory, job_id)
            state = row["status"]
            if state in {"accepted", "needs_input", "blocked"}:
                return
            try:
                check_bundle(job, row)
                contract = load_contract(job / "approved", row["pipeline"])
                candidate = snapshot_files(job, row["candidate_hash"], contract)
                if state == "editing":
                    worker = generate
                    if worker is None:
                        command = row["worker_command"]
                        worker = command_worker.CommandWorker(command) if command is not None else codex_worker.propose
                    edit(directory, job, row, contract, candidate, worker)
                elif state == "verifying":
                    passed, receipt = verify(job, row, contract, candidate, verify_candidate)
                    jobs.update(directory, job_id, status="accepted" if passed else "editing", detail=receipt)
                else:
                    raise ValueError(f"Unknown job state {state}")
            except Exception as exc:
                jobs.update(directory, job_id, status="blocked", detail=f"{type(exc).__name__}: {exc}")
                return


def apply(root, directory, job_id):
    """Install the accepted models after checking receipt and baseline identity."""
    row = jobs.read(directory, job_id)
    if row["status"] != "accepted":
        raise ValueError("Installation requires an accepted job")
    if row["workspace"] is None:
        raise ValueError("Historical job has no recorded installation baseline. Start a new job.")
    if row["workspace"] != str(root.resolve()):
        raise ValueError("Job belongs to another workspace")
    job = directory / job_id
    name = row["pipeline"]
    with jobs.workspace_lock(root, exclusive=True, applying=job_id) as marker:
        row = jobs.read(directory, job_id)
        check_bundle(job, row)
        contract = load_contract(job / "approved", name)
        accepted = accepted_models(job, row, contract)
        baseline = snapshot_files(job, row["baseline_hash"], contract)
        if marker.exists():
            recover_installation(root, marker, row["installed"], accepted, baseline)
        if jobs.digest(bundle(root, name)) != row["trusted_hash"]:
            raise ValueError("Approved contract or application changed. Start a new job.")
        current = candidate_files(root, contract)
        if row["installed"]:
            if current != accepted:
                raise ValueError("Installed SQL changed. Start a new job.")
        elif current != baseline:
            raise ValueError("Workspace SQL changed since job launch. Start a new job.")
        jobs.atomic(marker, job_id)
        changed = {path: sql for path, sql in accepted.items() if current.get(path) != sql}
        save_files(root, changed)
        save_files(root, guides(root, contract))
        if candidate_files(root, contract) != accepted:
            raise ValueError("Installed SQL differs from accepted candidate")
        jobs.update(directory, job_id, installed=1)
        marker.unlink()
    return {
        "job": job_id,
        "pipeline": name,
        "worker_turns": row["attempts"],
        "installed": list(accepted),
        "changed": list(changed),
    }


def accepted_models(job: Path, row: dict[str, Any], contract: dict[str, Any]) -> dict[str, str]:
    """Require the exact passing receipt and the full SQL snapshot it identifies."""
    revision = row["candidate_hash"]
    accepted = snapshot_files(job, revision, contract)
    if set(accepted) != set(modules(contract).values()):
        raise ValueError("Incomplete accepted candidate")
    receipt = (job / f"receipt-{row['attempts']}.json").read_text()
    if receipt != row["detail"] or not jobs.passing_receipt(row, json.loads(receipt)):
        raise ValueError("Acceptance receipt does not match the job and candidate")
    return accepted


def recover_installation(
    root: Path, marker: Path, installed: bool, accepted: Mapping[str, str], baseline: Mapping[str, str]
) -> None:
    """Undo only our interrupted writes. Preserve external edits and completed installations."""
    if not installed:
        for path, sql in accepted.items():
            try:
                target = file_at(root, path)
            except ValueError:
                continue  # A newly introduced symlink is an external edit.
            if target.is_file() and target.read_bytes() == sql.encode() and baseline.get(path) != sql:
                if path in baseline:
                    jobs.atomic(target, baseline[path])
                else:
                    target.unlink()
    marker.unlink()


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]), sys.argv[2])
    except BlockingIOError:
        pass
