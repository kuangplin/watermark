"""Persist build state and coordinate concurrent access to local jobs."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from collections.abc import Mapping
from typing import Any
from pathlib import Path


def digest(files):
    """Fingerprint named file contents in a stable order."""
    h = hashlib.sha256()
    for name, value in sorted(files.items()):
        h.update(json.dumps([name, value], ensure_ascii=True).encode())
    return h.hexdigest()


def directory(root):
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
def lock(path, *, exclusive=True, wait=True):
    """Hold a shared or exclusive filesystem lock for the caller."""
    with path.open("a") as stream:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(stream, mode | (0 if wait else fcntl.LOCK_NB))
        yield


@contextmanager
def workspace_lock(root, exclusive=False, *, applying=None):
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
def database(directory):
    """Open the job store and migrate missing fields under a write lock."""
    with closing(sqlite3.connect(directory / "jobs.sqlite", timeout=20)) as con, con:
        con.row_factory = sqlite3.Row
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


def read(directory, job_id):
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


def update(directory, job_id, **fields):
    """Persist supported job-state fields in one database transaction."""
    valid = {"status", "detail", "attempts", "answer", "candidate_hash", "installed"}
    if not set(fields).issubset(valid):
        raise ValueError("Unknown job field")
    columns = ", ".join(f"{key}=?" for key in fields)
    with database(directory) as con:
        con.execute(f"UPDATE jobs SET {columns} WHERE id=?", (*fields.values(), job_id))


def record_answer(directory, job_id, answer):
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


def atomic(path, text):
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


def receipt_identity(row: Mapping[str, Any], attempt: int) -> dict[str, Any]:
    """Bind both sides of a repair to one job, product and approved bundle."""
    return dict(job=row["id"], approved=row["trusted_hash"], pipeline=row["pipeline"], attempt=attempt)


def passing_receipt(row: Mapping[str, Any], report: dict[str, Any]) -> bool:
    """Use the same identity checks for installation and historical comparisons."""
    expected = receipt_identity(row, row["attempts"])
    expected["candidate"] = row["candidate_hash"]
    return report.get("passed") is True and all(report.get(k) == v for k, v in expected.items())


def installed_builds(workspace: Path, revisions: set[str]) -> dict[str, dict[str, dict]]:
    """Keep only requested revisions, distinguishing other builds from absent history."""
    path = directory(workspace) / "jobs.sqlite"
    if not path.is_file():
        return {}
    builds: dict[str, dict[str, dict]] = {}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as con:
            con.row_factory = sqlite3.Row
            query = """SELECT id, pipeline, attempts, candidate_hash, trusted_hash, detail
                       FROM jobs WHERE workspace=? AND installed=1 AND status='accepted'
                       AND json_valid(detail) ORDER BY rowid"""
            for row in con.execute(query, [str(workspace.resolve())]):
                report = json.loads(row["detail"])
                graph = report.get("lineage") if isinstance(report, dict) else None
                if not isinstance(graph, dict) or graph.get("product") != row["pipeline"]:
                    continue
                revision = graph.get("product_revision")
                if isinstance(revision, str) and len(revision) == 64 and passing_receipt(dict(row), report):
                    history = builds.setdefault(row["pipeline"], {})
                    if revision in revisions:
                        history[revision] = report
    except sqlite3.Error:
        return {}  # Warehouse evidence remains useful without build history.

    return builds


def compare_installed(workspace: Path, runs: list[dict[str, Any]], selected: str | None = None) -> dict | None:
    """Label local runs and return the selected run's columns from the same receipt."""
    local = [run for run in runs if run.get("build_match") == "unknown"]
    if not local:
        return None
    builds = installed_builds(workspace, {run["release_id"] for run in local})
    columns = None
    for run in local:
        if run["pipeline"] not in builds:
            continue
        report = builds[run["pipeline"]].get(run["release_id"])
        if not report:
            run["build_match"] = "different"
            continue
        graph = report["lineage"]
        run.update(build_match="matched", build_job=report["job"], lineage_fingerprint=graph.get("fingerprint"))
        if run["run"] == selected:
            columns = graph.get("layers", {}).get("refined", {}).get("columns")
    return columns
