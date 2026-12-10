"""Reviewed adapters. The contract selects from this fixed set of local readers."""
from adapters import csv_file, pubsub, sqlite_snapshot


def capture(source, spec):
    if spec["kind"] == "sqlite":
        return sqlite_snapshot.capture(source, spec["table"])
    return source.read_bytes()


def rows(payload, contract, optional=()):
    reader = {"csv": csv_file, "sqlite": sqlite_snapshot, "pubsub": pubsub}[contract["source"]["kind"]]
    return reader.rows(payload, contract["columns"], optional)


class LocalDelivery:
    """Bind an approved source and its input contract to the execution port."""
    def __init__(self, path, contract):
        self.path = path
        self.contract = contract
        self.name = path.name

    def capture(self):
        return capture(self.path, self.contract["source"])

    def rows(self, payload, optional=()):
        return rows(payload, self.contract, optional)
