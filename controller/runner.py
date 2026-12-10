import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

from controller import agent, jobs
from harness.contracts import load_contract, modules
from harness.telemetry import read_events, summaries

APP = Path(__file__).resolve().parents[1]


def file_at(root, name):
    path = root / name
    if path.resolve() != root.resolve() / name:
        raise ValueError(f"Unexpected symlink in pipeline file path: {name}")
    return path


def bundle(root, name):
    """Pin executable implementation from this installation and one approved contract."""
    contract = f"contracts/{name}/contract.json"
    files = {contract: file_at(root, contract).read_text(),
             agent.PROCEDURE: (APP / agent.PROCEDURE).read_text()}
    for folder in ("adapters", "harness", "controller"):
        for path in (APP / folder).rglob("*.py"):
            files[str(path.relative_to(APP))] = path.read_text()
    return files


def check_bundle(job, row):
    approved = job / "approved"
    contents = {str(path.relative_to(approved)): path.read_text()
                for path in approved.rglob("*") if path.is_file() and "__pycache__" not in path.parts}
    if jobs.digest(contents) != row["trusted_hash"]:
        raise ValueError("Approved local bundle changed")


def candidate_files(root, contract):
    contents = {}
    for name in modules(contract).values():
        path = file_at(root, name)
        if path.exists():
            contents[name] = path.read_text()
    return contents


def save_files(root, files):
    root.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        path = file_at(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        jobs.atomic(path, content)


def start(root, directory, name, budget, request):
    if budget < 1:
        raise ValueError("Budget must allow at least one model turn")
    with jobs.workspace_lock(root), jobs.lock(directory / "launch.lock"), jobs.database(directory) as con:
        contract = load_contract(root, name)
        trusted, candidate = bundle(root, name), candidate_files(root, contract)
        trust_hash, code_hash = jobs.digest(trusted), jobs.digest(candidate)
        key = jobs.digest({"pipeline": name, "workspace": str(root.resolve()), "request": request,
                           "trusted": trust_hash, "code": code_hash, "budget": budget})
        existing = con.execute("SELECT id FROM jobs WHERE launch_key=?", (key,)).fetchone()
        if existing:
            return existing["id"]
        job_id = uuid.uuid4().hex[:16]
        job = directory / job_id
        save_files(job / "approved", trusted)
        save_files(job / "candidate", candidate)
        save_files(job / "snapshots" / code_hash, candidate)
        con.execute("""INSERT INTO jobs
            (id, launch_key, status, detail, attempts, budget, answer, candidate_hash,
             trusted_hash, pipeline, baseline_hash, workspace)
            VALUES (?,?,'verifying','',0,?,'',?,?,?,?,?)""",
                    (job_id, key, budget, code_hash, trust_hash, name, code_hash, str(root.resolve())))
    return job_id


def spawn(directory, job_id):
    row = jobs.read(directory, job_id)
    if row["status"] in {"accepted", "blocked", "needs_input"}:
        return
    job = directory / job_id
    check_bundle(job, row)
    with (job / "controller.log").open("ab") as log:
        subprocess.Popen([sys.executable, "-B", "-m", "controller.runner", str(directory.resolve()), job_id],
                         cwd=job / "approved", stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True)


def resume(directory, job_id, answer=None):
    row = jobs.read(directory, job_id)
    if row["status"] == "needs_input":
        jobs.record_answer(directory, job_id, answer)
    elif answer is not None:
        raise ValueError("Supply an answer only for a pending question")
    elif row["status"] == "blocked":
        raise ValueError("Blocked job is terminal. Start a new --request after fixing the cause.")
    spawn(directory, job_id)


def snapshot_files(job, revision, contract):
    candidate = candidate_files(job / "snapshots" / revision, contract)
    if jobs.digest(candidate) != revision:
        raise ValueError("Candidate snapshot changed")
    return candidate


def verify(job, row, contract, candidate):
    revision = row["candidate_hash"]
    snapshot = job / "snapshots" / revision
    journal = job / f"pipeline-{row['attempts']}.sqlite"
    env = dict(os.environ, PIPE_TRACE_DB=str(journal), PIPE_TRACE_JOB=row["id"],
               PIPE_TRACE_ATTEMPT=str(row["attempts"]), PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-B", "-m", "harness.acceptance", row["pipeline"],
                           str(snapshot)], cwd=job / "approved", env=env, timeout=120,
                          capture_output=True, text=True)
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
    report.update(candidate=revision, approved=row["trusted_hash"], pipeline=row["pipeline"],
                  job=row["id"], attempt=row["attempts"], snapshot=str(snapshot), pipeline_journal=str(journal))
    receipt = json.dumps(report)
    jobs.atomic(job / f"receipt-{row['attempts']}.json", receipt)
    return report["passed"], receipt


def failure_for(job, row):
    for attempt in range(row["attempts"], -1, -1):
        path = job / f"receipt-{attempt}.json"
        if path.is_file():
            report = json.loads(path.read_text())
            if report["candidate"] == row["candidate_hash"] and not report["passed"]:
                return report
    raise ValueError("No verifier failure for this candidate")


def edit(directory, job, row, contract, candidate):
    failure = failure_for(job, row)
    if row["attempts"] >= row["budget"]:
        jobs.update(directory, row["id"], status="blocked",
                    detail="Model turn budget exhausted. " + json.dumps(failure))
        return
    response = agent.turn(job, contract, candidate, failure, row["answer"])
    action = response["action"]
    if action in {"needs_input", "blocked"}:
        if not response["message"].strip():
            raise ValueError("Codex returned an empty question or blocker")
        jobs.update(directory, row["id"], status=action, detail=response["message"])
        return
    if action != "repair" or not response["edits"]:
        raise ValueError("Codex returned no SQL edits")
    allowed = modules(contract)
    edits = {}
    for change in response["edits"]:
        model, sql = change["model"], change["sql"]
        if model not in allowed or allowed[model] in edits or not isinstance(sql, str) or not sql.strip():
            raise ValueError("Invalid or duplicate SQL model replacement")
        edits[allowed[model]] = sql
    candidate.update(edits)
    revision = jobs.digest(candidate)
    save_files(job / "snapshots" / revision, candidate)
    jobs.update(directory, row["id"], status="verifying", attempts=row["attempts"] + 1,
                candidate_hash=revision)


def run(directory, job_id):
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
                    edit(directory, job, row, contract, candidate)
                elif state == "verifying":
                    passed, receipt = verify(job, row, contract, candidate)
                    jobs.update(directory, job_id, status="accepted" if passed else "editing", detail=receipt)
                else:
                    raise ValueError(f"Unknown job state {state}")
            except Exception as exc:
                jobs.update(directory, job_id, status="blocked", detail=f"{type(exc).__name__}: {exc}")
                return


def apply(root, directory, job_id):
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
        check_bundle(job, row)
        if jobs.digest(bundle(root, name)) != row["trusted_hash"]:
            raise ValueError("Approved contract or application changed. Start a new job.")
        contract = load_contract(job / "approved", name)
        revision = row["candidate_hash"]
        accepted = snapshot_files(job, revision, contract)
        if set(accepted) != set(modules(contract).values()):
            raise ValueError("Incomplete accepted candidate")
        receipt = (job / f"receipt-{row['attempts']}.json").read_text()
        expected = dict(candidate=revision, approved=row["trusted_hash"], job=job_id,
                        pipeline=name, attempt=row["attempts"])
        report = json.loads(receipt)
        if (receipt != row["detail"] or report.get("passed") is not True or
                any(report.get(k) != value for k, value in expected.items())):
            raise ValueError("Acceptance receipt does not match the job and candidate")
        baseline = snapshot_files(job, row["baseline_hash"], contract)
        current = candidate_files(root, contract)
        if marker.exists():
            if any(current.get(k) not in (baseline.get(k), v) for k, v in accepted.items()):
                raise ValueError("Workspace SQL changed during interrupted installation")
        elif row["installed"]:
            if current != accepted:
                raise ValueError("Installed SQL changed. Start a new job.")
        elif current != baseline:
            raise ValueError("Workspace SQL changed since job launch. Start a new job.")
        jobs.atomic(marker, job_id)
        save_files(root, {k: v for k, v in accepted.items() if current.get(k) != v})
        if candidate_files(root, contract) != accepted:
            raise ValueError("Installed SQL differs from accepted candidate")
        jobs.update(directory, job_id, installed=1)
        marker.unlink()
    return {"job": job_id, "pipeline": name, "installed": list(accepted)}


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]), sys.argv[2])
    except BlockingIOError:
        pass
