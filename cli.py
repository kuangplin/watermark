import argparse
import json
import os
from uuid import uuid4
import subprocess
import sys
from pathlib import Path

from controller import jobs, runner
from harness.acceptance import verify
from harness.telemetry import journal_for, read_events, summaries
from harness.pipeline import ROOT, load_queries, reconcile_publication, run_delivery


def main():
    parser = argparse.ArgumentParser(description="Local sales pipeline and agent controller")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("check", "verify", "run", "demo", "ingest"):
        p = sub.add_parser(name)
        p.add_argument("pipeline", choices=["sales"])
        if name in ("run", "demo"):
            p.add_argument("--budget", type=int, choices=range(1, 6), default=2)
            p.add_argument("--request", default="approved-sales-v1")
        if name == "verify":
            p.add_argument("--seed", type=int)
        if name == "ingest":
            p.add_argument("csv", type=Path)
            p.add_argument("database", type=Path)
    for name in ("runs", "logs"):
        p = sub.add_parser(name)
        p.add_argument("pipeline", choices=["sales"])
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument("--database", type=Path, help="DuckDB file used by ingest")
        group.add_argument("--journal", type=Path, help="Explicit trace database")
        group.add_argument("--job", help="Verification job")
        p.add_argument("--attempt", type=int, help="Verification attempt, starting at zero")
        p.add_argument("--run", help="Filter to a specific delivery ID")
    for name in ("status", "resume"):
        p = sub.add_parser(name)
        p.add_argument("job")
        if name == "resume":
            p.add_argument("--answer")
    args = parser.parse_args()
    if args.cmd == "check":
        load_queries(ROOT)
        return subprocess.call([sys.executable, "-m", "ruff", "check", "."], cwd=ROOT)
    if args.cmd == "verify":
        directory = jobs.directory(ROOT)
        os.environ.setdefault("PIPE_TRACE_DB", str(directory / f"verify-{uuid4().hex}.sqlite"))
        report = verify(ROOT, args.seed)
        report["journal"] = os.environ["PIPE_TRACE_DB"]
        print(json.dumps(report, indent=2))
        return int(not report["passed"])
    if args.cmd == "ingest":
        journal = journal_for(args.database.resolve())
        try:
            run_id = run_delivery(args.database, args.csv, ROOT)
        except Exception as exc:
            print(json.dumps({"error": str(exc), "run": getattr(exc, "pipeline_run", None),
                              "journal": str(journal)}), file=sys.stderr)
            return 1
        print(json.dumps({"run": run_id, "journal": str(journal)}))
        return 0
    if args.cmd in ("runs", "logs"):
        if args.attempt is not None and not args.job:
            parser.error("--attempt requires --job")
        if args.job:
            state = jobs.directory(ROOT)
            row = jobs.read(state, args.job)
            attempt = row["attempts"] if args.attempt is None else args.attempt
            journal = state / args.job / f"pipeline-{attempt}.sqlite"
        else:
            journal = args.journal or journal_for(args.database.resolve())
        if not journal.is_file():
            parser.error(f"No recorded pipeline journal at {journal}")
        records = read_events(journal, args.run)
        if args.run and not records:
            parser.error("Unknown pipeline run in this journal")
        if args.cmd == "runs":
            records = summaries(records)
            if args.database:
                reconcile_publication(args.database, records)
        print(json.dumps(records, indent=2))
        return 0
    state = jobs.directory(ROOT)
    if args.cmd in ("run", "demo"):
        job = runner.start(ROOT, state, args.cmd == "demo", args.budget, args.request)
        runner.spawn(state, job)
    else:
        job = args.job
        row = jobs.read(state, job)
        if args.cmd == "resume":
            if row["status"] == "needs_input":
                if not args.answer:
                    parser.error("This job requires --answer")
                jobs.update(state, job, status="editing", answer=args.answer)
            elif args.answer:
                parser.error("Supply an answer only for a pending question")
            if row["status"] == "blocked":
                parser.error("Blocked job is terminal. Start a new --request after fixing the cause.")
            runner.spawn(state, job)
    print(json.dumps(jobs.read(state, job), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
