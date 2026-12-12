"""Route author commands to small services, keeping Docker optional."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

import duckdb

from controller.jobs import lock
from harness.contracts import identifier
from pipelines.common import release
from pipelines.common.product_layout import workspace_file
from watermark_project import operations, project


def arguments():
    """Keep environment, approval and replay options scoped to the relevant commands."""
    parser = argparse.ArgumentParser(prog="watermark", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="initialize a project here")
    serve = commands.add_parser("serve", help="run the project scheduler and Console in Docker")
    serve.add_argument("--env", choices=("local", "staging", "production"), default="local")
    for command in ("create", "build", "verify", "deploy", "run", "status", "logs", "rollback", "backfill"):
        sub = commands.add_parser(command)
        sub.add_argument("name")
        sub.add_argument("--json", action="store_true", help="print the full result in a terminal")
        if command == "build":
            sub.add_argument("--worker-command", type=json.loads, help="optional approved JSON argument array")
            sub.add_argument("--answer", help="answer a pending worker question for the same revision")
        if command == "create":
            sub.add_argument("--template", choices=("equipment", "store_returns"))
        if command not in ("create", "build"):
            sub.add_argument(
                "--env", choices=("local", "staging", "production"), default=None if command == "verify" else "local"
            )
        if command in ("deploy", "rollback"):
            sub.add_argument("--dry-run", action="store_true")
            sub.add_argument("--approve", metavar="RELEASE_SHA256")
        if command == "run":
            sub.add_argument("--run-id", help="raw run key to retry or assign")
            sub.add_argument("--interval-end", help="ISO 8601 timestamp with offset for a watched file")
        if command == "logs":
            sub.add_argument("--run", help="warehouse run UUID from status (latest.run or report.run)")
        if command == "backfill":
            sub.add_argument("--from", dest="first", type=int, required=True)
            sub.add_argument("--to", dest="last", type=int, required=True)
    return parser.parse_args(sys.argv[2:])


def dispatch(root, limit, args):
    """Use the same release checks for new deployments and rollbacks."""
    command = args.command
    if command == "init":
        return {"project": str(root)}
    data = workspace_file(root, f".watermark/{getattr(args, 'env', None) or 'local'}/{release.CATALOG}").parent
    if command == "serve":
        if not release.current_releases(data):
            raise ValueError("Deploy a pipeline before starting the project scheduler")
        return str(data)
    name = identifier(args.name)
    if command == "create":
        template = args.template or ("store_returns" if name == "store_returns" else "equipment")
        return project.scaffold(root, name, template)
    if command in ("build", "verify"):
        plan = project.compile_plan(root, name)
        if command == "verify":
            return operations.verify_target(data, plan, limit) if args.env else project.verify(plan)
        if args.worker_command is not None:
            return project.repair(root, plan, args.worker_command, args.answer)
        if args.answer:
            raise ValueError("Supply the same --worker-command when answering a worker")
        return project.build(plan)
    if command == "status":
        return operations.status(root, data, name, limit)
    if command == "logs":
        return {"events": operations.logs(data, name, args.run)}
    if command == "run":
        if args.env == "local" and not operations.active(data, name)[0]:
            package = operations.candidate(project.compile_plan(root, name), limit)
            operations.deploy(data, name, package, limit)
        return operations.run(data, name, run_id=args.run_id, interval=args.interval_end)
    if command == "backfill":
        from watermark_project.replay import backfill

        return backfill(data, name, args.first, args.last, limit)
    if command == "rollback":
        package = operations.previous(data, name)
    else:
        package = operations.candidate(project.compile_plan(root, name), limit)
    return operations.deploy(data, name, package, limit, dry_run=args.dry_run, approve=args.approve)


def summary(command, result):
    """Lead with the decision a person needs. Piped output retains the complete JSON."""
    if command == "status":
        key, report, feed = result["active"], result["report"], result["feed"]
        lines = [f"{result['pipeline']} · {result['environment']}"]
        lines.append(f"Active release {key[:12]}" if key else "No active release")
        lines.append(
            f"Visible report {report['release_id'][:12]} · {report['row_count']} rows"
            if report
            else result.get("report_error") or "No published report"
        )
        if report and result.get("report_error"):
            lines.append(result["report_error"])
        if result.get("author_error"):
            lines.append(result["author_error"])
        elif result["changed"]:
            lines.append("The working files differ from the active release" if key else "Ready to review")
        lines.append("Local examples verified" if result.get("verified") else "Local verification pending")
        if feed:
            lines.append(
                f"Captured {feed['checkpoint']} · Published {feed.get('published_checkpoint')} · Confirmed {feed.get('confirmed_checkpoint')}"
            )
            if "capture_to_read_seconds" in feed:
                lines.append(f"Capture to read {feed['capture_to_read_seconds']:.2f}s")
        if result["latest"]:
            lines.append(f"Latest delivery {result['latest']['run']} · {result['latest']['publication']}")
        if result["incidents"]:
            lines.append(f"Open deadline incidents {len(result['incidents'])}")
        return "\n".join(lines)
    if command == "verify":
        if "checks" in result:
            return f"Passed {len(result['checks'])} local checks and traced column lineage."
        return f"Confirmed {result['rows']} rows on {result['environment']} · {result['release_id']}"
    if command == "build":
        return f"Built {result['workspace']}"
    if command == "create":
        return f"Created {result['folder']} from {result['template']}. Review pipeline.yaml and tests/."
    if command in ("deploy", "rollback"):
        label = "Proposed release" if result["dry_run"] else "Active release"
        return f"{result['environment']} · {label} {result['release_id']}"
    if command == "logs":
        lines = [
            f"{e['at']}  {e['stage']}  {e['event']}  {e.get('operation', e.get('error_type', ''))}"
            for e in result["events"]
            if e["event"] not in ("operation_started", "operation_completed")
        ]
        return "\n".join(lines) or "No recorded deliveries"
    if command == "run":
        return f"Ran {result['raw_run']} · {result['release_id'][:12]}\n{result['database']}"
    if command == "backfill":
        return f"Replayed {len(result['reports'])} generations into {result['database']}"
    return result["project"]


def main():
    """Resolve a trusted project root and serialize local changes across commands."""
    os.umask(0o077)
    args = arguments()
    try:
        root, limit = project.discover(Path(sys.argv[1]), args.command)
        gate = workspace_file(root, ".watermark/project.lock")
        gate.parent.mkdir(exist_ok=True)
        with lock(gate):
            result = dispatch(root, limit, args)
        if args.command == "serve":
            print(result)
        elif sys.stdout.isatty() and not getattr(args, "json", False):
            print(summary(args.command, result))
        else:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError, sqlite3.Error, duckdb.Error) as exc:
        sys.exit(f"watermark: {exc}")


if __name__ == "__main__":
    main()
