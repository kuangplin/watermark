"""Persist build state and coordinate concurrent access to local jobs."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
import tempfile
import typing
from contextlib import contextmanager
from pathlib import Path


def digest(files: typing.Mapping[str, object]) -> str:
    """Fingerprint named file contents in a stable order."""
    h = hashlib.sha256()
    for name, value in sorted(files.items()):
        h.update(json.dumps([name, value], ensure_ascii=True).encode())
    return h.hexdigest()


def directory(root: Path) -> Path:
    """Locate workspace-specific state, preserving previously installed job histories."""
    key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]
    override = os.environ.get("PIPE_STATE_DIR")
    if override:
        path = Path(override).expanduser().resolve() / key
    else:
        support = Path.home() / "Library" / "Application Support"
        path = support / "watermark" / key
        # Existing jobs and running workers share their original SQLite store and locks.
        previous = support / "pipeline-lab" / key
        if previous.is_dir() and not path.exists():
            path = previous
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


@contextmanager
def lock(path: Path, *, exclusive: bool = True, wait: bool = True) -> typing.Iterator[None]:
    """Hold a shared or exclusive filesystem lock for the caller."""
    with path.open("a") as stream:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(stream, mode | (0 if wait else fcntl.LOCK_NB))
        yield


@contextmanager
def workspace_lock(root: Path, exclusive: bool = False, *, applying: str | None = None) -> typing.Iterator[Path]:
    """A reader sees a complete installed revision, including after a writer crash."""
    state = directory(root)
    marker = state / "pending-install"
    with lock(state / "workspace.lock", exclusive=exclusive):
        if marker.exists():
            interrupted = marker.read_text()
            if interrupted != applying:
                raise ValueError(f"Interrupted installation. Finish with ./pipe apply {interrupted}")
        yield marker


@contextmanager
def database(directory: Path) -> typing.Iterator[sqlite3.Connection]:
    """Open the job store and migrate missing fields under a write lock."""
    con = sqlite3.connect(directory / "jobs.sqlite", timeout=20)
    con.row_factory = sqlite3.Row
    try:
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, launch_key TEXT UNIQUE, status TEXT NOT NULL,
                detail TEXT NOT NULL, attempts INTEGER NOT NULL, budget INTEGER NOT NULL,
                answer TEXT NOT NULL, candidate_hash TEXT NOT NULL, trusted_hash TEXT NOT NULL)""")
            # Existing jobs keep their original pinned worker and receipts.
            additions = {
                "pipeline": "TEXT",
                "baseline_hash": "TEXT",
                "workspace": "TEXT",
                "installed": "INTEGER NOT NULL DEFAULT 0",
                "worker_command": "TEXT",
            }
            missing = additions.keys() - {r["name"] for r in con.execute("PRAGMA table_info(jobs)")}
            if missing:
                con.execute("BEGIN IMMEDIATE")
                present = {r["name"] for r in con.execute("PRAGMA table_info(jobs)")}
                for name, decl in additions.items():
                    if name not in present:
                        con.execute(f"ALTER TABLE jobs ADD COLUMN {name} {decl}")
                con.commit()
            yield con
    finally:
        con.close()


def read(directory: Path, job_id: str) -> dict[str, typing.Any]:
    """Read a job and recover its pipeline identity from older bundles."""
    with database(directory) as con:
        row = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown job")
    result = dict(row)
    if result["worker_command"] is not None:
        result["worker_command"] = json.loads(result["worker_command"])
    if result["pipeline"] is None:
        contracts = [
            p
            for p in (directory / job_id / "approved/contracts").glob("*/contract.*")
            if p.suffix in {".yaml", ".yml", ".json"}
        ]
        if len(contracts) == 1:
            result["pipeline"] = contracts[0].parent.name
    return result


def update(directory: Path, job_id: str, **fields: object) -> None:
    """Persist supported job-state fields in one database transaction."""
    valid = {"status", "detail", "attempts", "answer", "candidate_hash", "installed"}
    if not set(fields).issubset(valid):
        raise ValueError("Unknown job field")
    columns = ", ".join(f"{key}=?" for key in fields)
    with database(directory) as con:
        con.execute(f"UPDATE jobs SET {columns} WHERE id=?", (*fields.values(), job_id))


def record_answer(directory: Path, job_id: str, answer: str | None) -> None:
    """Store an operator clarification and resume the pending edit."""
    if not answer or not answer.strip():
        raise ValueError("This job requires a clarification with --answer")
    with database(directory) as con:
        changed = con.execute(
            """UPDATE jobs SET status='editing',answer=?
                                 WHERE id=? AND status='needs_input'""",
            (answer, job_id),
        )
        if changed.rowcount != 1:
            raise ValueError("Supply an answer only for a pending question")


def atomic(path: Path, text: str) -> None:
    # Unique names also avoid following a pre-existing staging symlink.
    """Flush completed text to a sibling file before replacing the destination."""
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as file:
        tmp = Path(file.name)
        try:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
