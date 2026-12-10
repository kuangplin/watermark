"""Reviewed adapters. The contract selects from this fixed set of local readers."""
from adapters import csv_file, pubsub, sqlite_snapshot


def capture(source, spec):
    if spec["kind"] == "sqlite":
        return sqlite_snapshot.capture(source, spec["table"])
    return source.read_bytes()


def rows(payload, contract):
    reader = {"csv": csv_file, "sqlite": sqlite_snapshot, "pubsub": pubsub}[contract["source"]["kind"]]
    return reader.rows(payload, contract["columns"])
