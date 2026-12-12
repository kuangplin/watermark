"""Independent acceptance using the owner's examples and disposable local sources."""

from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any
from tempfile import TemporaryDirectory

from harness.fixtures import fixture_file, quoted, write_source as write_source  # Preserve the fixture API.
from harness.lineage import build_lineage
from harness.metadata import parse_yaml
from pipelines.common.product_layout import layer_checks
from harness.pipeline import connect, product_revision, run_delivery
from harness.standards import sql_check
from harness.telemetry import journal_for, read_events


CRASH_EXIT = 73
ROOT = Path(__file__).resolve().parents[1]


def compare(actual, expected, label):
    """Raise a labeled verification failure when values differ."""
    if actual != expected:
        raise AssertionError(f"{label}: expected {str(expected)[:700]}, got {str(actual)[:700]}")


def table_rows(con, table, columns):
    """Fetch declared columns for comparison with expected rows."""
    name = quoted(table)
    schema = con.execute(f"DESCRIBE SELECT * FROM {name}").fetchall()
    compare([(row[0], row[1]) for row in schema], list(columns.items()), f"{table} schema")
    rows = con.execute(f"SELECT * FROM {name}").fetchall()
    return [tuple(cell.isoformat() if type(cell) is date else cell for cell in row) for row in rows]


def by_key(rows, columns, key, label):
    """Index records by the declared grain and reject conflicting keys."""
    positions = [list(columns).index(field) for field in key]
    indexed = {}
    for row in rows:
        row_key = tuple(row[index] for index in positions)
        if row_key in indexed:
            raise AssertionError(f"{label} has duplicate key {row_key}")
        indexed[row_key] = tuple(row)
    return indexed


def trusted_reference(contract, rows):
    """Derive expected trusted rows from the approved correction policy."""
    columns = list(contract["columns"])
    unique = dict.fromkeys(map(tuple, rows))
    corrections = contract.get("corrections")
    if not corrections:
        return by_key(unique, columns, contract["key"], "input")

    keys = [columns.index(name) for name in contract["key"]]
    order = [columns.index(corrections[name]) for name in ("revision", "updated_at")]
    versions = set()
    winners: dict[tuple[Any, ...], tuple[tuple[Any, ...], tuple[Any, ...]]] = {}
    for row in unique:
        key = tuple(row[i] for i in keys)
        rank = tuple(row[i] for i in order)
        if (key, rank) in versions:
            raise AssertionError(f"key_conflict: different input rows at {key}, {rank}")
        versions.add((key, rank))
        if key not in winners or rank > winners[key][0]:
            winners[key] = (rank, row)
    return {key: row for key, (_, row) in winners.items()}


def shuffle_variant(items, rng):
    """Produce a reordered fixture for the order-independence check."""
    result = list(items)
    rng.shuffle(result)
    if result == items and len(result) > 1:
        # Guarantee an order change when the list contains distinguishable entries.
        result = result[1:] + result[:1]
    return result


class Trial:
    """Run a verification scenario against an isolated candidate warehouse."""

    def __init__(self, work, label, contract, candidate):
        """Allocate the warehouse and fixture paths for this scenario."""
        self.work = work
        self.label = label
        self.contract = contract
        self.candidate = candidate
        self.db = work / f"{label}.duckdb"
        self.number = 0
        self.run_id = None
        self.raw = []

    def source(self, rows, columns=None):
        """Create a numbered source fixture from the supplied records."""
        self.number += 1
        stem = self.work / f"{self.label}-{self.number}"
        fields = self.contract["columns"] if columns is None else columns
        return fixture_file(stem, self.contract["source"], fields, rows)

    def deliver(self, rows, source=None):
        """Run the candidate pipeline against a fixture and track its input."""
        source = source or self.source(rows)
        self.run_id = run_delivery(self.db, source, self.candidate, self.contract, fixture=True)
        self.raw.extend(map(tuple, rows))

    def check_result(self, case):
        """Compare published tables with the contract example and trusted reference."""
        contract = self.contract
        name = contract["id"]
        output = contract["output"]
        with connect(self.db, read_only=True) as reader:
            raw = table_rows(reader, f"raw_{name}", contract["columns"])
            compare(Counter(raw), Counter(self.raw), "retained raw rows")
            trusted = table_rows(reader, f"trusted_{name}", contract["columns"])
            reference = trusted_reference(contract, self.raw)
            compare(by_key(trusted, contract["columns"], contract["key"], "trusted"), reference, "trusted rows")
            expected = by_key(case["expected"], output["columns"], output["key"], "approved output")
            rows = table_rows(reader, f"refined_{name}", output["columns"])
            compare(by_key(rows, output["columns"], output["key"], "refined"), expected, "refined rows")

    def publication(self):
        """Read the current published rows for rejection comparisons."""
        with connect(self.db, read_only=True) as reader:
            name = self.contract["id"]
            rows = table_rows(reader, f"refined_{name}", self.contract["output"]["columns"])
            markers = reader.execute(
                "SELECT run_id, row_count FROM pipeline_publications WHERE pipeline_id=? ORDER BY run_id", [name]
            ).fetchall()
            return Counter(rows), markers

    def reject(self, source, rules, extra_raw=(), early_checks=()):
        """Verify rejection evidence and preservation of the previous publication."""
        previous = self.publication()
        try:
            self.run_id = run_delivery(self.db, source, self.candidate, self.contract, fixture=True)
        except ValueError as exc:
            self.run_id = getattr(exc, "pipeline_run", None)
            diagnostic = getattr(exc, "diagnostic", {})
            rule = diagnostic.get("rule")
            if rule in early_checks and diagnostic.get("check_name") == rule:
                extra_raw = ()
            elif rule not in rules:
                raise AssertionError(f"expected rejection {sorted(rules)}, got {rule}: {exc}") from exc
        else:
            raise AssertionError(f"expected rejection {sorted(rules)}, delivery succeeded")
        compare(self.publication(), previous, "publication after rejection")
        with connect(self.db, read_only=True) as reader:
            raw = table_rows(reader, f"raw_{self.contract['id']}", self.contract["columns"])
            compare(Counter(raw), Counter(self.raw) + Counter(map(tuple, extra_raw)), "raw rows after rejection")
        return rule

    def named_rejection(self, fixture, baseline):
        """Replay a known-good baseline before checking the agreed rejection fixture."""
        for rows in baseline["deliveries"]:
            self.deliver(rows)
        self.check_result(baseline)
        previous = self.publication()
        if (self.run_id, len(baseline["expected"])) not in {(str(run), count) for run, count in previous[1]}:
            raise AssertionError("Baseline has no matching publication marker")
        expected = (fixture["stage"], fixture["check"])
        try:
            self.deliver(fixture["delivery"])
        except ValueError as exc:
            self.run_id = getattr(exc, "pipeline_run", None)
            events = read_events(journal_for(self.db), self.run_id) if self.run_id else []
            failures = [e for e in events if e["event"] == "stage_failed"]
            failure = failures[-1] if failures else {}
            actual = (failure.get("stage"), failure.get("check_name"))
            if actual != expected or "actual" not in failure or failure.get("expected") == failure["actual"]:
                raise AssertionError(f"expected a measured rejection by {expected}, got {actual}: {exc}") from exc
        else:
            raise AssertionError(f"expected rejection by {expected}, delivery succeeded")
        compare(self.publication(), previous, "refined rows and commit markers after named rejection")

    def crash_and_recover(self, contract_path, case):
        # Reuse the sole approved batch if the case has no earlier publication.
        """Interrupt a delivery and verify publication after replay."""
        batches = case["deliveries"]
        for rows in batches[:-1] or batches:
            self.deliver(rows)
        rows = batches[-1]
        previous = self.publication()
        previous_rows, previous_markers = previous
        rows_published = sum(previous_rows.values())
        if not any(str(run) == self.run_id and count == rows_published for run, count in previous_markers):
            raise AssertionError("Previous publication has no matching commit marker")

        source = self.source(rows)
        self.run_id = None
        child = subprocess.run(
            [
                sys.executable,
                "-m",
                "harness.acceptance",
                "--crash-worker",
                str(contract_path),
                str(self.db),
                str(source),
                str(self.candidate),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if child.returncode != CRASH_EXIT:
            if child.stdout.strip():
                failure = json.loads(child.stdout)
                self.run_id = failure.get("failed_delivery")
                raise AssertionError(f"crash worker failed: {failure.get('error')}")
            raise AssertionError(f"expected worker exit {CRASH_EXIT}, got {child.returncode}: {child.stderr[-600:]}")
        compare(self.publication(), previous, "last refined output after process death")
        self.run_id = run_delivery(
            self.db, source, self.candidate, self.contract, delivery_id="recovery-attempt", fixture=True
        )
        self.raw.extend(map(tuple, rows))
        self.check_result(case)
        _, recovered_markers = self.publication()
        compare(
            {(str(run), count) for run, count in recovered_markers},
            {(str(run), count) for run, count in previous_markers} | {(self.run_id, len(case["expected"]))},
            "commit markers after recovery",
        )


def check_stage_handoffs(trial, case):
    """Finish an older handoff after newer data arrived without overwriting newer results."""
    from pipelines.common.product_runtime import run_stage

    workspace, contract, database = trial.candidate, trial.contract, trial.db
    release = product_revision(workspace, contract)
    older, *newer = case["deliveries"]
    # A single batch still exercises two delivery IDs.
    if not newer:
        newer = [older]
    recent = {f"newer-{i}": rows for i, rows in enumerate(newer)}
    deliveries = {"older": older, **recent}
    for delivery, rows in deliveries.items():
        source = trial.source(rows)
        run_stage(workspace, contract, database, "raw", delivery, release, source=source, fixture=True)
    trusted = run_stage(workspace, contract, database, "trusted", "older", release)
    compare(trusted["row_count"], len(trusted_reference(contract, older)), "trusted reads original raw snapshot")
    for delivery in recent:
        run_stage(workspace, contract, database, "trusted", delivery, release)
        run_stage(workspace, contract, database, "refined", delivery, release)
    trial.raw = [tuple(row) for batch in deliveries.values() for row in batch]
    trial.check_result(case)
    previous = trial.publication()
    old = run_stage(workspace, contract, database, "refined", "older", release)
    compare(old["publication"], "superseded", "late run cannot replace newer refined result")
    compare(trial.publication(), previous, "current refined result and commit marker")


def malformed_source(trial, batch):
    """Create an input that violates the declared record structure."""
    columns = trial.contract["columns"]
    if batch:
        record = batch[0]
        for index, kind in enumerate(columns.values()):
            if kind != "VARCHAR":
                row = list(record)
                row[index] = "invalid-value"
                return trial.source([row, *batch[1:]]), {"input_type"}
    # An extra field also works for all-string schemas and empty approved inputs.
    extra_columns = [*columns, "__unexpected"]
    return trial.source([["bad"] * len(extra_columns)], extra_columns), {"input_columns", "input_shape"}


def conflicting_row(contract, record):
    """Change a non-key value while preserving the original business key."""
    row = list(record)
    for index, (name, kind) in enumerate(contract["columns"].items()):
        if name in contract["key"] or name in contract.get("corrections", {}).values():
            continue
        value = row[index]
        if kind == "BIGINT":
            row[index] = 0 if value is None else (value - 1 if value > 0 else value + 1)
        elif kind == "BOOLEAN":
            row[index] = not value
        elif kind == "DATE":
            row[index] = "2000-01-02" if value == "2000-01-01" else "2000-01-01"
        else:
            row[index] = (value or "") + "-changed"
        return row
    return None


class Acceptance:
    """Track the current trial so every failure points to its scenario and delivery."""

    def __init__(self, candidate, contract, work):
        """Keep disposable trials separate from the candidate under test."""
        self.candidate = Path(candidate).resolve()
        self.contract = contract
        self.work = work
        self.stage = "SQL standards"
        self.passed: list[str] = []
        self.trial: Trial | None = None

    def start(self, label, case, scenario):
        """Begin a scenario in its own database and journal."""
        self.stage = f"{case['name']} / {scenario}"
        self.trial = Trial(self.work, label, self.contract, self.candidate)
        return self.trial

    def examples(self, cases, rng):
        """Compare approved rows both in order and after a reordered replay."""
        self.stage = "approved examples"
        if not cases:
            raise ValueError("Approval requires at least one example")
        for index, case in enumerate(cases, 1):
            trial = self.start(f"example-{index}", case, "approved deliveries")
            for rows in case["deliveries"]:
                trial.deliver(rows)
            trial.check_result(case)
            self.passed.append(self.stage)

            deliveries = [shuffle_variant(rows, rng) for rows in shuffle_variant(case["deliveries"], rng)]
            variant = "reordered input and replay" if deliveries != case["deliveries"] else "delivery replay"
            trial = self.start(f"replay-{index}", case, variant)
            for rows in deliveries:
                trial.deliver(rows)
            trial.deliver(rng.choice([rows for rows in deliveries if rows] or deliveries))
            trial.check_result(case)
            self.passed.append(self.stage)

    def rejections(self, cases):
        """Require the named check to fail and the specified baseline to survive."""
        baselines = {case["name"]: case for case in cases}
        for index, fixture in enumerate(self.contract.get("rejections", []), 1):
            label = f"{fixture['stage']}.{fixture['check']} retains publication"
            trial = self.start(f"rejection-{index}", fixture, label)
            trial.named_rejection(fixture, baselines[fixture["baseline"]])
            self.passed.append(self.stage)

    def recovery(self, case):
        """Exercise stale handoffs and a real process kill against the richest example."""
        trial = self.start("handoff", case, "independent stage handoffs and stale retry")
        check_stage_handoffs(trial, case)
        self.passed.append(self.stage)
        trial = self.start("recovery", case, "publication process kill, restart and recovery")
        pinned = self.work / "approved-contract.json"
        pinned.write_text(json.dumps(self.contract), encoding="utf-8")
        trial.crash_and_recover(pinned, case)
        self.passed.append(self.stage)
        return trial

    def invalid_input(self, trial, case):
        """Prove malformed rows and conflicting identities cannot replace a recovered report."""
        self.stage = f"{case['name']} / malformed input retains publication"
        batch: list[list[Any]] = next((rows for rows in case["deliveries"] if rows), [])
        bad_source, rules = malformed_source(trial, batch)
        trial.reject(bad_source, rules)
        trial.check_result(case)
        self.passed.append(self.stage)
        conflict = conflicting_row(self.contract, batch[0]) if batch else None
        if conflict is not None:
            self.stage = f"{case['name']} / conflicting key retains publication"
            conflict_batch = [conflict, *batch[1:]]
            raw_layer = self.candidate / "pipelines" / "raw" / self.contract["id"] / "layer.yaml"
            early_checks = {check["name"] for check in layer_checks(parse_yaml(raw_layer.read_text()))}
            rejected_by = trial.reject(trial.source(conflict_batch), {"key_conflict"}, conflict_batch, early_checks)
            self.passed.append(f"{self.stage} (rejected by {rejected_by})")


def verify(candidate, contract, seed=None):
    """Run all mandatory scenarios in order and return a reproducible receipt."""
    seed = secrets.randbits(32) if seed is None else seed
    diagnostics = []
    with TemporaryDirectory() as temp:
        suite = Acceptance(candidate, contract, Path(temp))
        try:
            diagnostics = sql_check(candidate, contract)
            if diagnostics:
                raise ValueError(f"{len(diagnostics)} SQL standards diagnostic(s): {diagnostics[0]}")
            suite.passed.append(suite.stage)
            cases = contract["cases"]
            suite.examples(cases, random.Random(seed))
            suite.rejections(cases)
            richest = max(cases, key=lambda case: len({tuple(row) for rows in case["deliveries"] for row in rows}))
            recovered = suite.recovery(richest)
            suite.invalid_input(recovered, richest)
            suite.stage = "column lineage"
            lineage = build_lineage(suite.candidate, contract)
        except Exception as exc:
            failed_run = getattr(exc, "pipeline_run", None) or (suite.trial.run_id if suite.trial else None)
            outcome = dict(passed=False, failed=suite.stage, error=str(exc), failed_delivery=failed_run)
        else:
            outcome = dict(passed=True, failed=None, error=None, failed_delivery=None, lineage=lineage)
    return dict(seed=seed, checks=suite.passed, diagnostics=diagnostics, **outcome)


def main():
    """Execute verification or its crash worker from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crash-worker", nargs=4, metavar=("CONTRACT", "DB", "SOURCE", "SNAPSHOT"))
    parser.add_argument("--seed", type=int)
    parser.add_argument("pipeline", nargs="?")
    parser.add_argument("snapshot", type=Path, nargs="?")
    args = parser.parse_args()
    if args.crash_worker:
        contract_path, db, source, candidate = map(Path, args.crash_worker)
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        try:
            run_delivery(
                db,
                source,
                candidate,
                contract,
                before_commit=lambda: os._exit(CRASH_EXIT),
                delivery_id="recovery-attempt",
                fixture=True,
            )
        except Exception as exc:
            print(json.dumps({"error": str(exc), "failed_delivery": getattr(exc, "pipeline_run", None)}))
            return 1
        raise RuntimeError("Crash hook was never reached")
    if not args.pipeline or args.snapshot is None:
        parser.error("provide PIPELINE SNAPSHOT")
    from harness.contracts import load_contract

    report = verify(args.snapshot, load_contract(Path.cwd(), args.pipeline), args.seed)
    print(json.dumps(report))
    return int(not report["passed"])


if __name__ == "__main__":
    sys.exit(main())
