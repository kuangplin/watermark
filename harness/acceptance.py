"""Independent acceptance using the owner's examples and disposable local sources."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import secrets
import sqlite3
import subprocess
import sys
import typing
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb

from harness.lineage import build_lineage
from harness.metadata import parse_yaml
from harness.pipeline import connect, product_revision, run_delivery
from harness.standards import sql_check
from harness.telemetry import journal_for, read_events
from pipelines.common.product_layout import layer_checks

CRASH_EXIT = 73
ROOT = Path(__file__).resolve().parents[1]


def quoted(name: str) -> str:
    """Escape a DuckDB identifier before interpolating a verifier query."""
    return '"' + name.replace('"', '""') + '"'


def write_source(
    path: Path,
    source: typing.Mapping[str, typing.Any],
    columns: typing.Iterable[str],
    rows: typing.Iterable[typing.Sequence[typing.Any]],
) -> None:
    """Encode fixture rows using the source format in the contract."""
    kind = source["kind"]
    if kind == "csv":
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)
    elif kind == "sqlite":
        names = ", ".join(map(quoted, columns))
        slots = ", ".join("?" for _ in columns)
        table = quoted(source["table"])
        with closing(sqlite3.connect(path)) as con, con:
            con.execute(f"CREATE TABLE {table} ({names})")
            con.executemany(f"INSERT INTO {table} VALUES ({slots})", rows)
    elif kind in ("pubsub", "pipeline"):
        with path.open("w", encoding="utf-8") as stream:
            for row in rows:
                # A repeated logical message retains its ID across re-ordered captures.
                identity = hashlib.sha256(json.dumps(row).encode()).hexdigest()
                envelope = {"message_id": identity, "data": dict(zip(columns, row))}
                stream.write(json.dumps(envelope) + "\n")
    else:
        raise ValueError(f"Unsupported verification source {kind}")


def compare(actual: object, expected: object, label: str) -> None:
    """Raise a labeled verification failure when values differ."""
    if actual != expected:
        raise AssertionError(f"{label}: expected {str(expected)[:700]}, got {str(actual)[:700]}")


def table_rows(
    con: duckdb.DuckDBPyConnection, table: str, columns: typing.Mapping[str, str]
) -> list[tuple[typing.Any, ...]]:
    """Fetch declared columns for comparison with expected rows."""
    name = quoted(table)
    schema = con.execute(f"DESCRIBE SELECT * FROM {name}").fetchall()
    compare([(row[0], row[1]) for row in schema], list(columns.items()), f"{table} schema")
    rows = con.execute(f"SELECT * FROM {name}").fetchall()
    return [tuple(cell.isoformat() if type(cell) is date else cell for cell in row) for row in rows]


def by_key(
    rows: typing.Iterable[typing.Sequence[typing.Any]],
    columns: typing.Iterable[str],
    key: typing.Sequence[str],
    label: str,
) -> dict[tuple[typing.Any, ...], tuple[typing.Any, ...]]:
    """Index records by the declared grain and reject conflicting keys."""
    positions = [list(columns).index(field) for field in key]
    indexed = {}
    for row in rows:
        row_key = tuple(row[index] for index in positions)
        if row_key in indexed:
            raise AssertionError(f"{label} has duplicate key {row_key}")
        indexed[row_key] = tuple(row)
    return indexed


def trusted_reference(
    contract: dict[str, typing.Any], rows: typing.Iterable[typing.Sequence[typing.Any]]
) -> typing.Any:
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


_T = typing.TypeVar("_T")


def shuffle_variant(items: typing.Sequence[_T], rng: random.Random) -> list[_T]:
    """Produce a reordered fixture for the order-independence check."""
    result = list(items)
    rng.shuffle(result)
    if result == items and len(result) > 1:
        # Guarantee an order change when the list contains distinguishable entries.
        result = result[1:] + result[:1]
    return result


class Trial:
    """Run a verification scenario against an isolated candidate warehouse."""

    def __init__(self, work: Path, label: str, contract: dict[str, typing.Any], candidate: Path) -> None:
        """Allocate the warehouse and fixture paths for this scenario."""
        self.work = work
        self.label = label
        self.contract = contract
        self.candidate = candidate
        self.db = work / f"{label}.duckdb"
        self.number = 0
        self.run_id: str | None = None
        self.raw: list[tuple[typing.Any, ...]] = []

    def source(
        self, rows: typing.Iterable[typing.Sequence[typing.Any]], columns: typing.Iterable[str] | None = None
    ) -> Path:
        """Create a numbered source fixture from the supplied records."""
        self.number += 1
        spec = self.contract["source"]
        suffix = {
            "csv": "csv",
            "sqlite": "sqlite",
            "pubsub": "ndjson",
            "pipeline": "ndjson",
        }[spec["kind"]]
        path = self.work / f"{self.label}-{self.number}.{suffix}"
        write_source(path, spec, self.contract["columns"] if columns is None else columns, rows)
        return path

    def deliver(self, rows: typing.Iterable[typing.Sequence[typing.Any]], source: Path | None = None) -> None:
        """Run the candidate pipeline against a fixture and track its input."""
        source = source or self.source(rows)
        self.run_id = run_delivery(self.db, source, self.candidate, self.contract, fixture=True)
        self.raw.extend(map(tuple, rows))

    def check_result(self, case: dict[str, typing.Any]) -> None:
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

    def publication(self) -> tuple[typing.Any, typing.Any]:
        """Read the current published rows for rejection comparisons."""
        with connect(self.db, read_only=True) as reader:
            name = self.contract["id"]
            rows = table_rows(reader, f"refined_{name}", self.contract["output"]["columns"])
            markers = reader.execute(
                "SELECT run_id, row_count FROM pipeline_publications WHERE pipeline_id=? ORDER BY run_id",
                [name],
            ).fetchall()
            return Counter(rows), markers

    def reject(
        self,
        source: Path,
        rules: typing.Collection[str],
        extra_raw: typing.Iterable[typing.Sequence[typing.Any]] = (),
        early_checks: typing.Collection[str] = (),
    ) -> typing.Any:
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

    def named_rejection(self, fixture: dict[str, typing.Any], baseline: dict[str, typing.Any]) -> None:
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

    def crash_and_recover(self, contract_path: typing.Any, case: dict[str, typing.Any]) -> None:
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
            self.db,
            source,
            self.candidate,
            self.contract,
            delivery_id="recovery-attempt",
            fixture=True,
        )
        self.raw.extend(map(tuple, rows))
        self.check_result(case)
        _, recovered_markers = self.publication()
        compare(
            {(str(run), count) for run, count in recovered_markers},
            {(str(run), count) for run, count in previous_markers} | {(self.run_id, len(case["expected"]))},
            "commit markers after recovery",
        )


def check_stage_handoffs(trial: Trial, case: dict[str, typing.Any]) -> None:
    """Finish an older handoff after newer data arrived without overwriting newer results."""
    from pipelines.common.product_runtime import run_stage

    workspace, contract, database = trial.candidate, trial.contract, trial.db
    release = product_revision(workspace, contract)
    batches = case["deliveries"]
    older = batches[0]
    newer_batches = batches[1:] or [older]
    run_stage(
        workspace,
        contract,
        database,
        "raw",
        "older",
        release,
        source=trial.source(older),
        fixture=True,
    )
    for index, rows in enumerate(newer_batches):
        run_stage(
            workspace,
            contract,
            database,
            "raw",
            f"newer-{index}",
            release,
            source=trial.source(rows),
            fixture=True,
        )
    trusted = run_stage(workspace, contract, database, "trusted", "older", release)
    compare(trusted["row_count"], len(trusted_reference(contract, older)), "trusted reads original raw snapshot")
    for index in range(len(newer_batches)):
        delivery = f"newer-{index}"
        run_stage(workspace, contract, database, "trusted", delivery, release)
        run_stage(workspace, contract, database, "refined", delivery, release)
    trial.raw = [tuple(row) for batch in [older, *newer_batches] for row in batch]
    trial.check_result(case)
    previous = trial.publication()
    old = run_stage(workspace, contract, database, "refined", "older", release)
    compare(old["publication"], "superseded", "late run cannot replace newer refined result")
    compare(trial.publication(), previous, "current refined result and commit marker")


def malformed_source(trial: Trial, batch: list[list[typing.Any]]) -> tuple[Path, set[str]]:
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


def conflicting_row(contract: dict[str, typing.Any], record: typing.Sequence[typing.Any]) -> list[typing.Any] | None:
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


def verify(candidate: Path, contract: dict[str, typing.Any], seed: typing.Any = None) -> dict[str, typing.Any]:
    """Exercise acceptance scenarios using a replayable random seed."""
    seed = secrets.randbits(32) if seed is None else seed
    rng = random.Random(seed)
    passed = []
    stage = "SQL standards"
    trial = None
    diagnostics = []
    try:
        diagnostics = sql_check(candidate, contract)
        if diagnostics:
            raise ValueError(f"{len(diagnostics)} SQL standards diagnostic(s): {diagnostics[0]}")
        passed.append(stage)
        stage = "approved examples"
        with TemporaryDirectory() as temp:
            work = Path(temp)
            candidate = Path(candidate).resolve()
            cases = contract["cases"]
            if not cases:
                raise ValueError("Approval requires at least one example")
            for index, case in enumerate(cases):
                stage = f"{case['name']} / approved deliveries"
                trial = Trial(work, f"example-{index + 1}", contract, candidate)
                for rows in case["deliveries"]:
                    trial.deliver(rows)
                trial.check_result(case)
                passed.append(stage)

                deliveries = [shuffle_variant(rows, rng) for rows in shuffle_variant(case["deliveries"], rng)]
                variant = "reordered input and replay" if deliveries != case["deliveries"] else "delivery replay"
                stage = f"{case['name']} / {variant}"
                trial = Trial(work, f"replay-{index + 1}", contract, candidate)
                for rows in deliveries:
                    trial.deliver(rows)
                trial.deliver(rng.choice([rows for rows in deliveries if rows] or deliveries))
                trial.check_result(case)
                passed.append(stage)

            baselines = {case["name"]: case for case in cases}
            for index, fixture in enumerate(contract.get("rejections", [])):
                stage = f"{fixture['name']} / {fixture['stage']}.{fixture['check']} retains publication"
                trial = Trial(work, f"rejection-{index + 1}", contract, candidate)
                trial.named_rejection(fixture, baselines[fixture["baseline"]])
                passed.append(stage)

            case = max(
                cases,
                key=lambda c: len({tuple(row) for rows in c["deliveries"] for row in rows}),
            )
            stage = f"{case['name']} / independent stage handoffs and stale retry"
            trial = Trial(work, "handoff", contract, candidate)
            check_stage_handoffs(trial, case)
            passed.append(stage)
            stage = f"{case['name']} / publication process kill, restart and recovery"
            trial = Trial(work, "recovery", contract, candidate)
            pinned = work / "approved-contract.json"
            pinned.write_text(json.dumps(contract), encoding="utf-8")
            trial.crash_and_recover(pinned, case)
            passed.append(stage)

            stage = f"{case['name']} / malformed input retains publication"
            batch: list[list[Any]] = next((rows for rows in case["deliveries"] if rows), [])
            record = batch[0] if batch else None
            bad_source, rules = malformed_source(trial, batch)
            trial.reject(bad_source, rules)
            trial.check_result(case)
            passed.append(stage)

            conflict = conflicting_row(contract, record) if record is not None else None
            if conflict is not None:
                stage = f"{case['name']} / conflicting key retains publication"
                conflict_batch = [conflict, *batch[1:]]
                raw_layer = candidate / "pipelines" / "raw" / contract["id"] / "layer.yaml"
                early_checks = {check["name"] for check in layer_checks(parse_yaml(raw_layer.read_text()))}
                rejected_by = trial.reject(
                    trial.source(conflict_batch),
                    {"key_conflict"},
                    conflict_batch,
                    early_checks,
                )
                passed.append(f"{stage} (rejected by {rejected_by})")
        stage = "column lineage"
        lineage = build_lineage(candidate, contract)
    except Exception as exc:
        return {
            "passed": False,
            "seed": seed,
            "checks": passed,
            "failed": stage,
            "diagnostics": diagnostics,
            "error": str(exc),
            "failed_delivery": getattr(exc, "pipeline_run", None) or (trial.run_id if trial is not None else None),
        }
    return {
        "passed": True,
        "seed": seed,
        "lineage": lineage,
        "checks": passed,
        "failed": None,
        "diagnostics": diagnostics,
        "error": None,
        "failed_delivery": None,
    }


def main() -> int:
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
