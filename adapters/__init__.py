"""Reviewed adapters. The contract selects from this fixed set of local readers."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from adapters import csv_file, pubsub, sqlite_snapshot
from pipelines.common.records import Cell
from pipelines.common.source_formats import DELIMITERS


def capture(source: Path, spec: Mapping[str, str]) -> bytes:
    """Freeze the source bytes for subsequent contract-driven reads."""
    if spec["kind"] == "sqlite":
        return sqlite_snapshot.capture(source, spec["table"])
    return source.read_bytes()


def rows(payload: bytes, contract: dict[str, Any], optional: Collection[str] = ()) -> Iterator[tuple[Cell, ...]]:
    """Decode a captured payload using its approved source adapter."""
    kind = contract["source"]["kind"]
    if kind in DELIMITERS:
        return csv_file.rows(payload, contract["columns"], optional, delimiter=DELIMITERS[kind], kind=kind)
    reader = {"sqlite": sqlite_snapshot, "pubsub": pubsub, "pipeline": pubsub}[kind]
    return reader.rows(payload, contract["columns"], optional)


class LocalDelivery:
    """Bind an approved source and its input contract to the execution port."""

    def __init__(self, path: Path, contract: dict[str, Any]) -> None:
        """Pair the input path with its approved source declaration."""
        self.path = path
        self.contract = contract
        self.name = path.name

    def capture(self) -> bytes:
        """Freeze the source bytes for subsequent contract-driven reads."""
        return capture(self.path, self.contract["source"])

    def rows(self, payload: bytes, optional: Collection[str] = ()) -> Iterator[tuple[Cell, ...]]:
        """Decode a captured payload using its approved source adapter."""
        return rows(payload, self.contract, optional)


@dataclass(frozen=True)
class UpstreamInput:
    """Select one exact, locally committed upstream snapshot by its run UUID."""

    run: str


@dataclass(frozen=True)
class CapturedInput:
    """Replay a checked payload without opening its original source."""

    name: str
    payload: bytes
