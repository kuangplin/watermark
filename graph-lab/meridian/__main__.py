"""Run the same exercises locally without a web browser."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import duckdb

from . import HOME
from .build import Record, compile_project, framework, freeze, publish, seed
from .graph import RUNTIME, compare
from .reports import reconcile
from .runtime import Store
from .tools import Request, execute


def doctor(root: Path) -> Record:
    """Separate a working lesson from the optional tools for creating fresh evidence."""
    store = Store(root)
    evidence = reconcile(store)
    graph = compare(store)
    missing = []
    try:
        help_text = subprocess.run(
            [framework(), "semantic", "--help"], capture_output=True, text=True, timeout=15, check=True
        ).stdout
        if any(name not in help_text for name in ("profile", "adopt", "compile", "measure")):
            missing.append("Update Watermark to a revision with semantic compile support")
    except (ValueError, OSError, subprocess.SubprocessError):
        missing.append("Set WATERMARK_HOME to a prepared Watermark checkout with its host tools")
    if not os.access(RUNTIME / "ontop", os.X_OK):
        missing.append("Install the Ontop CLI in Watermark-Lab/runtime")
    if not any(os.access(p, os.X_OK) for p in RUNTIME.glob("jdk*/Contents/Home/bin/java")):
        missing.append("Place Java 21 under Watermark-Lab/runtime/jdk*/Contents/Home")
    if not any((RUNTIME / "jdbc").glob("*duckdb*.jar")):
        missing.append("Add DuckDB JDBC to Watermark-Lab/runtime/jdbc")
    return dict(
        mode=store.mode,
        checksPassed=evidence["passed"],
        failed=[c["name"] for c in evidence["controls"] if not c["passed"]],
        matchingBindings=len(graph["virtual"]["bindings"]),
        recordedQuery=graph["virtual"]["id"],
        missingBuildTools=missing,
        next="Use the sample or install the missing tools" if missing else "Run build for fresh evidence",
    )


def build(root: Path) -> Record:
    """Complete the public command path, including an actual virtual query."""
    publish(root)
    return compile_project(root)


def main() -> None:
    """Use a compact command surface. Destructive exercises always target scratch copies."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HOME, help="private project and learner state")
    actions = parser.add_subparsers(dest="action", required=True)
    for name in (
        "seed",
        "doctor",
        "build",
        "compile",
        "freeze",
        "overview",
        "checks",
        "compare",
        "desk",
        "history",
        "guide",
        "benchmark",
    ):
        actions.add_parser(name)
    for name in ("trace", "product", "metric", "lineage", "impact"):
        cmd = actions.add_parser(name)
        cmd.add_argument("name")
        if name == "metric":
            cmd.add_argument("--group", default="")
            cmd.add_argument("--filter", dest="conditions", action="append", default=[])
    actions.add_parser("legacy").add_argument("--period", default="both")
    actions.add_parser("ask").add_argument("question")
    actions.add_parser("graph").add_argument("--refresh", action="store_true")
    actions.add_parser("tool", help="JSON Request from stdin")
    args = vars(parser.parse_args())
    root = args.pop("root").resolve()
    action = args["action"]
    if action == "seed":
        seed(root)
        output: Record = dict(project=str(root))
    elif action == "doctor":
        output = doctor(root)
    elif action == "build":
        output = build(root)
    elif action == "compile":
        output = compile_project(root)
    elif action == "freeze":
        freeze(root)
        output = dict(exported=True)
    elif action == "benchmark":
        from .benchmark import evaluate

        output = evaluate(Store(root))
        if output["failed"]:
            raise ValueError(json.dumps(output["failed"]))
    else:
        if action == "metric":
            filters = {}
            for item in args.pop("conditions"):
                key, sep, value = item.partition("=")
                if not sep or key in filters:
                    raise ValueError("Use each --filter dimension=value once")
                filters[key] = value
            args["filters"] = filters
        request = (
            Request.model_validate_json(sys.stdin.read(32001))
            if action == "tool"
            else Request.model_validate(args)
        )
        output = execute(Store(root), request)
    print(json.dumps(output, indent=2, allow_nan=False, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, duckdb.Error, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
