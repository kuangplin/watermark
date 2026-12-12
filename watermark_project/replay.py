"""Backfill an inclusive generation range into a separate, inspectable DuckDB file."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from adapters import CapturedInput
from adapters.duckdb_analytics import connect
from pipelines.common import release
from pipelines.common.product_runtime import read_publication, run_stage
from pipelines.common.product_layout import workspace_file


def history(database, name, first, last, limit):
    """Freeze the committed raw prefix, including history needed to reconstruct corrections."""
    if not 1 <= first <= last or not database.is_file():
        raise ValueError("Choose an existing range of positive raw generations")
    with connect(database, read_only=True) as reader:
        reader.begin()
        reader.execute("""
            CREATE TEMP VIEW captured AS
            SELECT d.*, s.result FROM watermark_state.deliveries d
            JOIN watermark_state.stages s USING(run_id) WHERE s.stage='raw'
        """)
        where = " FROM captured WHERE product=? AND generation<=?"
        args = [name, last]
        size, count = reader.execute(
            "SELECT sum(octet_length(payload)), count(*) FILTER (WHERE generation>=?)" + where, [first, *args]
        ).fetchall()[0]
        if count != last - first + 1:
            raise ValueError("Range includes an uncommitted or missing raw generation")
        if size > limit:
            raise ValueError("Replay history exceeds max_input_bytes")
        return reader.execute(
            "SELECT generation, delivery, release_id, source_name, payload, result" + where + " ORDER BY generation",
            args,
        ).fetchall()


def backfill(data, name, first, last, limit):
    """Use each original release and raw receipt. Never touch live publications or cursors."""
    records = history(release.product_paths(data)[1], name, first, last, limit)
    target = workspace_file(data, f"backfills/{name}-{uuid4().hex}.duckdb")
    target.parent.mkdir(exist_ok=True)
    reports = []
    with closing(sqlite3.connect((data / release.CATALOG).as_uri() + "?mode=ro", uri=True)) as db:
        for generation, delivery, key, source, payload, receipt in records:
            body, _ = release.package(db, name + "_raw", key)
            manifest = json.loads(body)
            proof = json.loads(receipt)
            coverage = proof.get("coverage")
            checksum = proof.get("payload_sha256") or (coverage or {}).get("payload_sha256")
            if not manifest.get("input_mode") and release.validate_manifest(manifest)["source"]["kind"] != "sqlite":
                checksum = manifest["input_sha256"]
            if proof["release_id"] != key or proof["delivery"] != delivery or release.digest(payload) != checksum:
                raise ValueError(f"Capture integrity check failed for generation {generation}")
            with TemporaryDirectory() as temp:
                workspace = Path(temp).resolve()
                release.materialize(workspace, manifest)
                args = (workspace, release.validate_manifest(manifest), target)
                captured = CapturedInput(source, payload)
                raw = run_stage(*args, "raw", delivery, key, source=captured, coverage=coverage)
                if generation < first:
                    continue
                # Raw is append-only. A late retry can add rows to this prefix
                # that were absent when the original delivery froze its history.
                if raw["row_count"] != proof["row_count"]:
                    raise ValueError(f"Cannot reproduce raw history for generation {generation}")
                run_stage(*args, "trusted", delivery, key)
                result = run_stage(*args, "refined", delivery, key)
                if not read_publication(target, name, result):
                    raise ValueError("Backfill read confirmation failed")
                reports.append(dict(generation=generation, release_id=key, rows=result["row_count"], run=result["run"]))
    return {"database": str(target), "reports": reports}
