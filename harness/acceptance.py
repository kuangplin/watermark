"""Independent acceptance using the owner's examples and disposable local sources."""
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
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.pipeline import connect, product_revision, run_delivery
from harness.standards import sql_check


CRASH_EXIT = 73
ROOT = Path(__file__).resolve().parents[1]


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def write_source(path, source, columns, rows):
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
    elif kind == "pubsub":
        with path.open("w", encoding="utf-8") as stream:
            for row in rows:
                # A repeated logical message retains its ID across re-ordered captures.
                identity = hashlib.sha256(json.dumps(row).encode()).hexdigest()
                envelope = {"message_id": identity, "data": dict(zip(columns, row))}
                stream.write(json.dumps(envelope) + "\n")
    else:
        raise ValueError(f"Unsupported verification source {kind}")


def compare(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {str(expected)[:700]}, got {str(actual)[:700]}")


def table_rows(con, table, columns):
    name = quoted(table)
    schema = con.execute(f"DESCRIBE SELECT * FROM {name}").fetchall()
    compare([(row[0], row[1]) for row in schema], list(columns.items()), f"{table} schema")
    rows = con.execute(f"SELECT * FROM {name}").fetchall()
    return [tuple(cell.isoformat() if type(cell) is date else cell for cell in row) for row in rows]


def by_key(rows, columns, key, label):
    positions = [list(columns).index(field) for field in key]
    indexed = {}
    for row in rows:
        row_key = tuple(row[index] for index in positions)
        if row_key in indexed:
            raise AssertionError(f"{label} has duplicate key {row_key}")
        indexed[row_key] = tuple(row)
    return indexed


def shuffle_variant(items, rng):
    result = list(items)
    rng.shuffle(result)
    if result == items and len(result) > 1:
        # Guarantee an order change when the list contains distinguishable entries.
        result = result[1:] + result[:1]
    return result


class Trial:
    def __init__(self, work, label, contract, candidate):
        self.work = work
        self.label = label
        self.contract = contract
        self.candidate = candidate
        self.db = work / f"{label}.duckdb"
        self.number = 0
        self.run_id = None
        self.raw = []

    def source(self, rows, columns=None):
        self.number += 1
        spec = self.contract["source"]
        suffix = {"csv": "csv", "sqlite": "sqlite", "pubsub": "ndjson"}[spec["kind"]]
        path = self.work / f"{self.label}-{self.number}.{suffix}"
        write_source(path, spec, self.contract["columns"] if columns is None else columns, rows)
        return path

    def deliver(self, rows, source=None):
        source = source or self.source(rows)
        self.run_id = run_delivery(self.db, source, self.candidate, self.contract)
        self.raw.extend(map(tuple, rows))

    def check_result(self, case):
        contract = self.contract
        name = contract["id"]
        output = contract["output"]
        with connect(self.db) as reader:
            raw = table_rows(reader, f"raw_{name}", contract["columns"])
            compare(Counter(raw), Counter(self.raw), "retained raw rows")
            trusted = table_rows(reader, f"trusted_{name}", contract["columns"])
            reference = by_key(dict.fromkeys(self.raw), contract["columns"], contract["key"], "input")
            compare(by_key(trusted, contract["columns"], contract["key"], "trusted"), reference,
                    "trusted rows")
            expected = by_key(case["expected"], output["columns"], output["key"], "approved output")
            layers = ("refined",) if contract["version"] == 2 else ("refined", "published")
            for layer in layers:
                rows = table_rows(reader, f"{layer}_{name}", output["columns"])
                compare(by_key(rows, output["columns"], output["key"], layer), expected, f"{layer} rows")

    def publication(self):
        with connect(self.db) as reader:
            name = self.contract["id"]
            final_layer = "refined" if self.contract["version"] == 2 else "published"
            rows = table_rows(reader, f"{final_layer}_{name}", self.contract["output"]["columns"])
            markers = reader.execute(
                "SELECT run_id, row_count FROM pipeline_publications WHERE pipeline_id=? ORDER BY run_id",
                [name],
            ).fetchall()
            return Counter(rows), markers

    def reject(self, source, rules, extra_raw=()):
        previous = self.publication()
        try:
            self.run_id = run_delivery(self.db, source, self.candidate, self.contract)
        except ValueError as exc:
            self.run_id = getattr(exc, "pipeline_run", None)
            rule = getattr(exc, "diagnostic", {}).get("rule")
            if rule not in rules:
                raise AssertionError(f"expected rejection {sorted(rules)}, got {rule}: {exc}") from exc
        else:
            raise AssertionError(f"expected rejection {sorted(rules)}, delivery succeeded")
        compare(self.publication(), previous, "publication after rejection")
        landed = quoted(f"landed_{self.contract['id']}")
        with connect(self.db) as reader:
            if self.contract["version"] == 1:
                retained = reader.execute(
                    f"SELECT payload FROM {landed} WHERE delivery_id=? AND source_name=?",
                    [self.run_id, source.name],
                ).fetchall()
            raw = table_rows(reader, f"raw_{self.contract['id']}", self.contract["columns"])
            compare(Counter(raw), Counter(self.raw) + Counter(map(tuple, extra_raw)),
                    "raw rows after rejection")
        if self.contract["version"] == 2:
            return
        compare(len(retained), 1, "retained rejected delivery")
        if self.contract["source"]["kind"] != "sqlite":
            compare(retained[0][0], source.read_bytes(), "retained rejected bytes")
        elif not retained[0][0]:
            raise AssertionError("rejected SQLite snapshot is empty")

    def crash_and_recover(self, contract_path, case):
        # Withhold a distinct approved fact when available, so the pending batch
        # can change the analyst's result. The final expectation stays owner-supplied.
        records = list(dict.fromkeys(tuple(row) for rows in case["deliveries"] for row in rows))
        if len(records) > 1:
            self.deliver(records[:-1])
            rows = records[-1:]
        else:
            rows = records
            self.deliver(rows)
        previous = self.publication()
        previous_rows, previous_markers = previous
        rows_published = sum(previous_rows.values())
        if not any(str(run) == self.run_id and count == rows_published for run, count in previous_markers):
            raise AssertionError("Previous publication has no matching commit marker")

        source = self.source(rows)
        self.run_id = None
        child = subprocess.run(
            [sys.executable, "-m", "harness.acceptance", "--crash-worker", str(contract_path),
             str(self.db), str(source), str(self.candidate)], cwd=ROOT,
            capture_output=True, text=True, timeout=30,
        )
        if child.returncode != CRASH_EXIT:
            if child.stdout.strip():
                failure = json.loads(child.stdout)
                self.run_id = failure.get("failed_delivery")
                raise AssertionError(f"crash worker failed: {failure.get('error')}")
            raise AssertionError(f"expected worker exit {CRASH_EXIT}, got {child.returncode}: "
                                 f"{child.stderr[-600:]}")
        if self.contract["version"] == 2:
            compare(self.publication(), previous, "last refined output after process death")
            self.run_id = run_delivery(self.db, source, self.candidate, self.contract, delivery_id="recovery-attempt")
            self.raw.extend(map(tuple, rows))
        else:
            self._recover_legacy(rows, source, previous)
        self.check_result(case)
        _, recovered_markers = self.publication()
        compare({(str(run), count) for run, count in recovered_markers},
                {(str(run), count) for run, count in previous_markers}
                | {(self.run_id, len(case["expected"]))}, "commit markers after recovery")

    def _recover_legacy(self, rows, source, previous):
        with connect(self.db) as reader:
            landed = quoted(f"landed_{self.contract['id']}")
            retained = reader.execute(f"SELECT delivery_id FROM {landed} WHERE source_name=?",
                                      [source.name]).fetchone()
            if retained is None:
                raise AssertionError("No retained delivery from crash worker")
            self.run_id = str(retained[0])
        self.raw.extend(map(tuple, rows))  # landing and raw precede the publish transaction
        compare(self.publication(), previous, "last committed publication after process death")
        self.deliver(rows, source)


def check_stage_handoffs(trial, case):
    """Finish an older handoff after newer data arrived without overwriting newer results."""
    from harness.product_runtime import run_stage
    workspace, contract, database = trial.candidate, trial.contract, trial.db
    release = product_revision(workspace, contract)
    batches = case["deliveries"]
    older = batches[0]
    newer = [row for batch in batches[1:] for row in batch]
    run_stage(workspace, contract, database, "raw", "older", release, source=trial.source(older))
    run_stage(workspace, contract, database, "raw", "newer", release, source=trial.source(newer))
    trusted = run_stage(workspace, contract, database, "trusted", "older", release)
    compare(trusted["row_count"], len(set(map(tuple, older))), "trusted reads original raw snapshot")
    run_stage(workspace, contract, database, "trusted", "newer", release)
    run_stage(workspace, contract, database, "refined", "newer", release)
    trial.raw = list(map(tuple, older + newer))
    trial.check_result(case)
    previous = trial.publication()
    old = run_stage(workspace, contract, database, "refined", "older", release)
    compare(old["publication"], "superseded", "late run cannot replace newer refined result")
    compare(trial.publication(), previous, "current refined result and commit marker")


def malformed_source(trial, record):
    columns = trial.contract["columns"]
    if record is not None:
        for index, kind in enumerate(columns.values()):
            if kind != "VARCHAR":
                row = list(record)
                row[index] = "invalid-value"
                return trial.source([row]), {"input_type"}
    # An extra field also works for all-string schemas and empty approved inputs.
    extra_columns = [*columns, "__unexpected"]
    return trial.source([["bad"] * len(extra_columns)], extra_columns), {"input_columns", "input_shape"}


def conflicting_row(contract, record):
    row = list(record)
    for index, (name, kind) in enumerate(contract["columns"].items()):
        if name in contract["key"]:
            continue
        value = row[index]
        if kind == "BIGINT":
            row[index] = value - 1 if value > 0 else value + 1
        elif kind == "BOOLEAN":
            row[index] = not value
        elif kind == "DATE":
            row[index] = "2000-01-02" if value == "2000-01-01" else "2000-01-01"
        else:
            row[index] = value + "-changed"
        return row
    return None


def verify(candidate, contract, seed=None):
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

            case = max(cases, key=lambda c: len({tuple(row) for rows in c["deliveries"] for row in rows}))
            if contract["version"] == 2:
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
            record = next((row for delivery in case["deliveries"] for row in delivery), None)
            bad_source, rules = malformed_source(trial, record)
            trial.reject(bad_source, rules)
            trial.check_result(case)
            passed.append(stage)

            conflict = conflicting_row(contract, record) if record is not None else None
            if conflict is not None:
                stage = f"{case['name']} / conflicting key retains publication"
                trial.reject(trial.source([conflict]), {"key_conflict"}, [conflict])
                passed.append(stage)
    except Exception as exc:
        return {"passed": False, "seed": seed, "checks": passed, "failed": stage,
                "diagnostics": diagnostics, "error": str(exc), "failed_delivery": getattr(exc, "pipeline_run", None)
                or (trial.run_id if trial is not None else None)}
    return {"passed": True, "seed": seed, "checks": passed, "failed": None,
            "diagnostics": diagnostics, "error": None, "failed_delivery": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crash-worker", nargs=4, metavar=("CONTRACT", "DB", "SOURCE", "SNAPSHOT"))
    parser.add_argument("pipeline", nargs="?")
    parser.add_argument("snapshot", type=Path, nargs="?")
    args = parser.parse_args()
    if args.crash_worker:
        contract_path, db, source, candidate = map(Path, args.crash_worker)
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        try:
            run_delivery(db, source, candidate, contract, before_commit=lambda: os._exit(CRASH_EXIT),
                         delivery_id="recovery-attempt")
        except Exception as exc:
            print(json.dumps({"error": str(exc), "failed_delivery": getattr(exc, "pipeline_run", None)}))
            return 1
        raise RuntimeError("Crash hook was never reached")
    if not args.pipeline or args.snapshot is None:
        parser.error("provide PIPELINE SNAPSHOT")
    from harness.contracts import load_contract
    report = verify(args.snapshot, load_contract(Path.cwd(), args.pipeline))
    print(json.dumps(report))
    return int(not report["passed"])


if __name__ == "__main__":
    sys.exit(main())
