"""Freeze the first observed final file and record durable per-interval cutoff decisions."""

from __future__ import annotations

import os
import sqlite3
import stat
import typing
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness.contracts import identifier


class FileCutoff(TimeoutError):
    """The interval permanently missed its configured file deadline."""


class FilePending(Exception):
    """The raw task can release its executor and check again later."""


def utc(value: datetime | str) -> datetime:
    """Normalize interval keys and observations to aware UTC datetimes."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.utcoffset() is None:
        raise ValueError("Expected an aware interval or observation time")
    return value.astimezone(timezone.utc)


def final_file(path: Path) -> bytes | None:
    """Open a regular final inode without following symlinks or blocking on a FIFO."""
    with ExitStack() as stack:
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            inbox = os.open(path.parent.parent, directory_flags)
            stack.callback(os.close, inbox)
            product = os.open(path.parent.name, directory_flags, dir_fd=inbox)
            stack.callback(os.close, product)
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=product)
        except FileNotFoundError:
            return None
        stack.callback(os.close, fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"Expected a regular inbox file: {path}")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return stream.read()


def observation(
    data: Path,
    name: str,
    interval_end: datetime | str,
    watch: dict[str, typing.Any],
    now: datetime | None,
    contents: bool,
) -> tuple[str | None, str | bytes | None] | None:
    """Serialize first observations and select only metadata when monitoring."""
    end = utc(interval_end)
    basename = end.strftime(watch["pattern"])
    if not basename or basename in {".", ".."} or Path(basename).name != basename:
        raise ValueError("Expected a final filename inside the product inbox")
    path = data / "inbox" / identifier(name) / basename
    key = (name, end.isoformat())
    with (
        closing(sqlite3.connect(data / "file-arrivals.sqlite", timeout=30)) as con,
        con,
    ):
        con.execute("""CREATE TABLE IF NOT EXISTS arrivals(
            product TEXT, interval_end TEXT, observed_at TEXT, input BLOB,
            PRIMARY KEY(product,interval_end))""")
        con.execute("BEGIN IMMEDIATE")
        column = "input" if contents else "observed_at"
        row = con.execute(
            f"SELECT observed_at,{column} FROM arrivals WHERE product=? AND interval_end=?",
            key,
        ).fetchone()
        if row:
            return row
        observed = utc(now) if now is not None else datetime.now(timezone.utc)
        deadline = end + timedelta(seconds=watch["deadline_seconds"])
        hard = watch.get("on_late", "wait") == "fail"
        payload = None if hard and observed > deadline else final_file(path)
        if payload is None and (not hard or observed < deadline):
            return None
        instant = observed.isoformat() if payload is not None else None
        con.execute("INSERT INTO arrivals VALUES(?,?,?,?)", (*key, instant, payload))
        return instant, payload if contents else instant


def observe_file(
    data: Path, name: str, interval_end: datetime | str, watch: dict[str, typing.Any], *, now: datetime | None = None
) -> bytes | None:
    """Return captured bytes, signal a pending file, or raise a durable hard cutoff."""
    row = observation(data, name, interval_end, watch, now, True)
    if row is None:
        return None
    if row[0] is None:
        raise FileCutoff(f"{name} missed the file deadline for {interval_end}")
    return typing.cast(bytes, row[1])


def arrival_time(
    data: Path, name: str, interval_end: datetime | str, watch: dict[str, typing.Any], *, now: datetime | None = None
) -> datetime | None:
    """Capture a newly observed final file and return its first observation for SLA reporting."""
    row = observation(data, name, interval_end, watch, now, False)
    return utc(row[0]) if row and row[0] else None
