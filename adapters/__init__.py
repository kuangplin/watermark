"""Reviewed adapters. The contract selects from this fixed set of local readers."""

from dataclasses import dataclass

from adapters import csv_file, pubsub, sqlite_snapshot


def capture(source, spec):
    """Freeze the source bytes for subsequent contract-driven reads."""
    if spec["kind"] == "sqlite":
        return sqlite_snapshot.capture(source, spec["table"])
    return source.read_bytes()


def rows(payload, contract, optional=()):
    """Decode a captured payload using its approved source adapter."""
    reader = {
        "csv": csv_file,
        "sqlite": sqlite_snapshot,
        "pubsub": pubsub,
        "pipeline": pubsub,
    }[contract["source"]["kind"]]
    return reader.rows(payload, contract["columns"], optional)


class LocalDelivery:
    """Bind an approved source and its input contract to the execution port."""

    def __init__(self, path, contract):
        """Pair the input path with its approved source declaration."""
        self.path = path
        self.contract = contract
        self.name = path.name

    def capture(self):
        """Freeze the source bytes for subsequent contract-driven reads."""
        return capture(self.path, self.contract["source"])

    def rows(self, payload, optional=()):
        """Decode a captured payload using its approved source adapter."""
        return rows(payload, self.contract, optional)


@dataclass(frozen=True)
class UpstreamInput:
    """Select one exact, locally committed upstream snapshot by its run UUID."""

    run: str
