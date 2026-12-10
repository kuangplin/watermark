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

from harness.pipeline import connect, run_delivery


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
            published = table_rows(reader, f"published_{name}", output["columns"])
            compare(by_key(published, output["columns"], output["key"], "published"),
                    by_key(case["expected"], output["columns"], output["key"], "approved output"),
                    "published rows")

    def publication(self):
        with connect(self.db) as reader:
            name = self.contract["id"]
            rows = table_rows(reader, f"published_{name}", self.contract["output"]["columns"])
            markers = reader.execute(
                "SELECT run_id, row_count FROM pipeline_publications WHERE pipeline_id=? ORDER BY run_id",
                [name],
            ).fetchall()
            return Counter(rows), markers

    def reject(self, source, rules):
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
            retained = reader.execute(
                f"SELECT payload FROM {landed} WHERE delivery_id=? AND source_name=?",
                [self.run_id, source.name],
            ).fetchall()
        compare(len(retained), 1, "retained rejected delivery")
        if self.contract["source"]["kind"] != "sqlite":
            compare(retained[0][0], source.read_bytes(), "retained rejected bytes")
        elif not retained[0][0]:
            raise AssertionError("rejected SQLite snapshot is empty")

    def crash_and_recover(self, contract_path, case):
        deliveries = case["deliveries"]
        # Use an observed prior publication for rollback and the owner's final rows for recovery.
        # A one-delivery example tests a crash during replay, including its transaction marker.
        for rows in deliveries[:-1] or deliveries:
            self.deliver(rows)
        previous = self.publication()
        rows = deliveries[-1]
        source = self.source(rows)
        child = subprocess.run(
            [sys.executable, "-m", "harness.acceptance", "--crash-worker", str(contract_path),
             str(self.db), str(source), str(self.candidate)], cwd=ROOT,
            capture_output=True, text=True, timeout=30,
        )
        if child.returncode != CRASH_EXIT:
            raise AssertionError(f"expected worker exit {CRASH_EXIT}, got {child.returncode}: "
                                 f"{child.stderr[-600:]}")
        self.raw.extend(map(tuple, rows))  # landing and raw precede the publish transaction
        compare(self.publication(), previous, "last committed publication after process death")
        self.deliver(rows, source)
        self.check_result(case)


def malformed_source(trial, record):
    columns = trial.contract["columns"]
    row = list(record)
    for index, kind in enumerate(columns.values()):
        if kind != "VARCHAR":
            row[index] = "invalid-value"
            return trial.source([row]), {"input_type"}
    extra = "__unexpected"
    while extra in columns:
        extra += "_"
    return trial.source([row + ["extra"]], [*columns, extra]), {"input_columns", "input_shape"}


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
    stage = "approved examples"
    trial = None
    try:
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

                stage = f"{case['name']} / reordered deliveries and replay"
                trial = Trial(work, f"replay-{index + 1}", contract, candidate)
                deliveries = shuffle_variant(case["deliveries"], rng)
                for rows in deliveries:
                    trial.deliver(shuffle_variant(rows, rng))
                trial.deliver(rng.choice([rows for rows in deliveries if rows] or deliveries))
                trial.check_result(case)
                passed.append(stage)

            # Prefer a case that exercises different deliveries on either side of the crash.
            case = max(cases, key=lambda c: (len(c["deliveries"]) > 1, sum(map(len, c["deliveries"]))))
            stage = f"{case['name']} / publication process kill, restart and recovery"
            trial = Trial(work, "recovery", contract, candidate)
            pinned = work / "approved-contract.json"
            pinned.write_text(json.dumps(contract), encoding="utf-8")
            trial.crash_and_recover(pinned, case)
            passed.append(stage)

            source_case = next((c for c in cases if any(c["deliveries"])), None)
            if source_case is not None:
                stage = f"{source_case['name']} / malformed input retains publication"
                trial = Trial(work, "rejections", contract, candidate)
                for rows in source_case["deliveries"]:
                    trial.deliver(rows)
                record = next(row for delivery in source_case["deliveries"] for row in delivery)
                bad_source, rules = malformed_source(trial, record)
                trial.reject(bad_source, rules)
                trial.check_result(source_case)
                passed.append(stage)

                conflict = conflicting_row(contract, record)
                if conflict is not None:
                    stage = f"{source_case['name']} / conflicting key retains publication"
                    trial.reject(trial.source([conflict]), {"key_conflict"})
                    passed.append(stage)
            else:
                # Even an approved empty result can check malformed fields at the source boundary.
                stage = f"{case['name']} / malformed input retains publication"
                trial.reject(trial.source([["unexpected"]], ["__unexpected_column"]),
                             {"input_columns", "input_shape"})
                passed.append(stage)
    except Exception as exc:
        return {"passed": False, "seed": seed, "checks": passed, "failed": stage,
                "error": str(exc), "failed_delivery": getattr(exc, "pipeline_run", None)
                or (trial.run_id if trial is not None else None)}
    return {"passed": True, "seed": seed, "checks": passed, "failed": None,
            "error": None, "failed_delivery": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crash-worker", nargs=4, metavar=("CONTRACT", "DB", "SOURCE", "SNAPSHOT"))
    parser.add_argument("pipeline", nargs="?")
    parser.add_argument("snapshot", type=Path, nargs="?")
    args = parser.parse_args()
    if args.crash_worker:
        contract_path, db, source, candidate = map(Path, args.crash_worker)
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        run_delivery(db, source, candidate, contract, before_commit=lambda: os._exit(CRASH_EXIT))
        raise RuntimeError("Crash hook was never reached")
    if not args.pipeline or args.snapshot is None:
        parser.error("provide PIPELINE SNAPSHOT")
    from harness.contracts import load_contract
    report = verify(args.snapshot, load_contract(Path.cwd(), args.pipeline))
    print(json.dumps(report))
    return int(not report["passed"])


if __name__ == "__main__":
    sys.exit(main())
