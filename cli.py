"""Start at main to see which commands change a workspace and which only read it.

Build jobs can outlive this process. Ingestion runs here under a shared workspace
lock so an installation cannot replace SQL halfway through a delivery.
"""

from __future__ import annotations

import argparse

import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from controller import jobs, runner
from harness import contracts
from pipelines.common.file_map import guides
from pipelines.common import product_layout
from harness.metadata import yaml_text
from harness.telemetry import journal_for, read_events, summaries

APP = Path(__file__).resolve().parent


def main():
    """Dispatch the selected pipeline operation and report its outcome."""
    args = parser().parse_args()
    root = args.workspace.expanduser().resolve()
    if getattr(args, "name", None):
        contracts.identifier(args.name)
    if args.cmd in ("runs", "logs"):
        investigate(root, args)
        return 0
    if args.cmd == "feed-status":
        from pipelines.common.incremental import incremental_status

        emit(incremental_status(args.database.resolve(), args.name))
        return 0
    if args.cmd == "list":
        products = names(root)
        data = {"pipelines": products}
        if args.metadata:
            data["metadata"] = {name: contracts.pipeline_tags(contracts.load_contract(root, name)) for name in products}
        emit(data)
        return 0
    if args.cmd == "lineage":
        with jobs.workspace_lock(root):
            emit(inspect_lineage(root, args.name, args.with_upstreams))
        return 0
    if args.cmd == "create":
        dest = register(root, args.name, args.contract)
        emit({"pipeline": args.name, "contract": str(dest), "next": "run"})
        return 0
    if args.cmd in ("run", "build"):
        return start_build(root, args)
    state = jobs.directory(root)
    if args.cmd in ("apply", "resume", "status"):
        return manage_job(root, state, args)

    with jobs.workspace_lock(root):
        if args.cmd == "check":
            return check_workspace(root, args.name)
        contract = contracts.load_contract(root, args.name)
        if args.cmd == "verify":
            return verify_product(root, state, contract, args.seed)
        if args.cmd in ("ingest", "ingest-upstream"):
            return ingest(root, contract, args)
    raise ValueError(f"Unknown command {args.cmd}")


def ingest(root, contract, args):
    """Test a frozen product, then run that same copy against the requested target."""
    from controller.verifier import verify_snapshot
    from harness.pipeline import run_delivery

    journal = journal_for(args.database.resolve())
    try:
        with TemporaryDirectory() as temp:
            work = Path(temp)
            definitions = product_layout.product_files(root, contract)
            contracts.validate_dependencies(root, contract)
            current = contract
            while True:
                definitions[f"contracts/{current['id']}/contract.yaml"] = yaml_text(current)
                if current["source"]["kind"] != "pipeline":
                    break
                current = contracts.load_contract(root, current["source"]["product"])
            runner.save_files(work, definitions)
            receipt = verify_snapshot(work, args.name)
            run = run_delivery(
                args.database,
                getattr(args, "input", None),
                work,
                contract,
                upstream_run=getattr(args, "upstream_run", None),
            )
    except Exception as exc:
        emit({"error": str(exc), "run": getattr(exc, "pipeline_run", None), "journal": str(journal)})
        return 1
    emit(
        {
            "pipeline": args.name,
            "run": run,
            "journal": str(journal),
            "verified_revision": receipt["lineage"]["product_revision"],
        }
    )
    return 0


def verify_product(root, state, contract, seed):
    """Run the examples in disposable databases and retain the evidence."""
    from harness.acceptance import verify

    os.environ.setdefault("PIPE_TRACE_DB", str(state / f"verify-{uuid4().hex}.sqlite"))
    report = verify(root, contract, seed)
    report["journal"] = os.environ["PIPE_TRACE_DB"]
    emit(report)
    return int(not report["passed"])


def check_workspace(root, name):
    """Check the factory and either one product or all installed products."""
    from harness.standards import framework_check, product_check

    issues = framework_check(APP)
    selected = [name] if name else names(root)
    for product in selected:
        issues.extend(product_check(root, product))
    emit({"passed": not issues, "pipelines": selected, "diagnostics": issues})
    return int(bool(issues))


def start_build(root, args):
    """Run starts a background job. Build also registers, waits and installs."""
    from harness.standards import framework_check

    if args.cmd == "build":
        register(root, args.name, args.contract)
    state = jobs.directory(root)
    issues = framework_check(APP)
    if issues:
        emit({"passed": False, "gate": "python_standards", "diagnostics": issues})
        return 1
    job = runner.start(root, state, args.name, args.budget, args.request, worker_command=args.worker_command)
    runner.spawn(state, job)
    if args.cmd == "run":
        emit(jobs.read(state, job))
        return 0

    print(f"Local job {job}", file=sys.stderr, flush=True)
    info = wait_for_build(state, job)
    if info["status"] == "accepted":
        emit(runner.apply(root, state, job))
        return 0
    emit(info)
    return 1


def wait_for_build(state, job):
    """Poll until a decision, restarting only when no worker holds the lock."""
    next_health_check = time.monotonic() + 5
    restarts = 0
    while True:
        info = jobs.read(state, job)
        if info["status"] in ("needs_input", "blocked", "accepted"):
            return info
        if time.monotonic() >= next_health_check:
            next_health_check = time.monotonic() + 5
            try:
                with jobs.lock(state / job / "worker.lock", wait=False):
                    pass
            except BlockingIOError:
                pass
            else:
                if restarts >= 3:
                    raise RuntimeError(f"Controller stopped repeatedly. Inspect status and resume job {job}.")
                runner.spawn(state, job)
                restarts += 1
        time.sleep(0.5)


def manage_job(root, state, args):
    """Apply an accepted job or report its latest state after any resume."""
    if args.cmd == "apply":
        emit(runner.apply(root, state, args.job))
        return 0
    if args.cmd == "resume":
        runner.resume(state, args.job, args.answer)
    emit(jobs.read(state, args.job))
    return 0


def register(root, name, source):
    """Install a validated source contract into the selected workspace."""
    source = Path(source)
    source_text = source.read_text()
    data = contracts.parse_contract(source_text, source.suffix)
    if data["id"] != name:
        raise ValueError("Requested name differs from the approved contract ID")
    with jobs.workspace_lock(root, exclusive=True):
        dest = contracts.contract_path(root, name)
        if any(p.is_symlink() for p in [dest, dest.parent, dest.parent.parent]):
            raise ValueError("Contract registration requires a regular workspace path")
        if dest.exists():
            # Column order defines the positional rows in the approved fixtures.
            prior = contracts.load_contract(root, name)
            if (
                prior != data
                or list(prior["columns"]) != list(data["columns"])
                or list(prior["output"]["columns"]) != list(data["output"]["columns"])
            ):
                raise ValueError("Different contract already registered. Review and version the change explicitly.")
        contracts.validate_dependencies(root, data)
        support = product_layout.read_files(root, data, initialize=True)
        for stage in product_layout.STAGES:
            marker = f"pipelines/{stage}/{name}/checks/.gitkeep"
            product_layout.workspace_file(root.resolve(), marker)
            support[marker] = ""
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = source_text if source.suffix.lower() in {".yaml", ".yml"} else yaml_text(data)
            jobs.atomic(dest, content)
        runner.save_files(root, {k: v for k, v in support.items() if not (root / k).exists()})
        runner.save_files(root, guides(root, data))
    return dest


def investigate(root, args):
    """Gather execution and publication evidence for a selected delivery."""
    from harness.pipeline import reconcile_publication

    if args.attempt is not None and (not args.job or args.attempt < 0):
        raise ValueError("--attempt requires --job and a nonnegative number")
    if args.job:
        state = jobs.directory(root)
        row = jobs.read(state, args.job)
        if row["pipeline"] != args.name:
            raise ValueError("Job belongs to a different pipeline")
        job = state / args.job
        if args.attempt is None:
            available = [
                int(p.stem.split("-")[-1]) for p in job.glob("pipeline-*.sqlite") if p.stem.split("-")[-1].isdigit()
            ]
            if not available:
                raise ValueError("No delivery journal for this job yet. Inspect its status and receipt.")
            attempt = max(available)
        else:
            attempt = args.attempt
        journal = job / f"pipeline-{attempt}.sqlite"
    else:
        journal = args.journal or journal_for(args.database.resolve())
    if not journal.is_file():
        raise ValueError(f"No pipeline journal at {journal}")
    records = read_events(journal, args.run, pipeline=args.name)
    if args.run and not records:
        raise ValueError("Unknown pipeline delivery in this journal")
    if args.cmd == "runs":
        records = summaries(records)
        if args.database:
            reconcile_publication(args.database, records)
            jobs.compare_installed(root, records)
    emit(records)


def inspect_lineage(root: Path, name: str, with_upstreams: bool = False) -> dict[str, Any]:
    """Read working lineage and optionally include each explicitly linked upstream."""
    from harness.lineage import build_lineage

    reports: dict[str, dict[str, Any]] = {}
    current: str | None = name
    while current:
        if current in reports:
            raise ValueError("Pipeline dependency cycle: " + " → ".join([*reports, current]))
        contract = contracts.load_contract(root, current)
        reports[current] = build_lineage(root, contract)
        source = contract["source"]
        current = source.get("product") if with_upstreams and source["kind"] == "pipeline" else None
    if with_upstreams:
        return {"pipeline": name, "products": reports}
    return reports[name]


def emit(data):
    """Write a JSON result to the command's output stream."""
    print(json.dumps(data, indent=2, default=str), flush=True)


def names(root):
    """List product identifiers with an installed contract."""
    return sorted(
        {
            p.parent.name
            for p in (root / "contracts").glob("*/contract.*")
            if p.suffix in {".yaml", ".yml", ".json"} and contracts.contract_path(root, p.parent.name).is_file()
        }
    )


def worker_command(value):
    """Parse the worker command argument for a build request."""
    try:
        command = json.loads(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Expected a JSON array of command arguments") from exc
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(arg, str) and "\0" not in arg for arg in command)
        or not command[0]
    ):
        raise argparse.ArgumentTypeError("Expected an executable and its arguments as a JSON array")
    return command


def parser():
    """Define the command vocabulary and its workspace options."""
    p = argparse.ArgumentParser(description="Create and verify local data pipelines")
    p.add_argument("--workspace", type=Path, default=APP)
    sub = p.add_subparsers(dest="cmd", required=True)
    catalog = sub.add_parser("list")
    catalog.add_argument("--metadata", action="store_true", help="Include owners, priorities, tags, and PII summaries")
    lineage = sub.add_parser("lineage", help="Show column dependencies in the working product")
    lineage.add_argument("name")
    lineage.add_argument("--with-upstreams", action="store_true", help="Include linked upstream product lineage")
    status = sub.add_parser("feed-status", help="Read the last incremental poll and durable cursor")
    status.add_argument("name")
    status.add_argument("--database", type=Path, required=True)
    for command in ("create", "build", "run", "verify", "ingest", "check"):
        cmd = sub.add_parser(command)
        if command == "check":
            cmd.add_argument("name", nargs="?")
        else:
            cmd.add_argument("name")
        if command in ("create", "build"):
            cmd.add_argument("--contract", required=True, type=Path)
        if command in ("build", "run"):
            cmd.add_argument("--budget", type=int, choices=range(1, 6), default=3)
            cmd.add_argument("--request", default="approved-contract")
            cmd.add_argument(
                "--worker-command",
                type=worker_command,
                metavar="JSON_ARGV",
                help="Run this local coding worker instead of the default Codex adapter",
            )
        if command == "verify":
            cmd.add_argument("--seed", type=int)
        if command == "ingest":
            cmd.add_argument("input", type=Path)
            cmd.add_argument("database", type=Path)
    upstream = sub.add_parser("ingest-upstream", help="Deliver from an explicitly selected upstream snapshot")
    upstream.add_argument("name")
    upstream.add_argument("database", type=Path)
    upstream.add_argument("--upstream-run", required=True)
    for command in ("status", "apply", "resume"):
        cmd = sub.add_parser(command)
        cmd.add_argument("job")
        if command == "resume":
            cmd.add_argument("--answer")
    for command in ("logs", "runs"):
        cmd = sub.add_parser(command)
        cmd.add_argument("name")
        group = cmd.add_mutually_exclusive_group(required=True)
        group.add_argument("--database", type=Path)
        group.add_argument("--journal", type=Path)
        group.add_argument("--job")
        cmd.add_argument("--attempt", type=int)
        cmd.add_argument("--run")
    return p


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
