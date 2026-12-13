"""Promote retained artifacts and run the same three transactions as Airflow."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from uuid import uuid4

from adapters.duckdb_analytics import reconcile_publication
from harness.contracts import pipeline_tags
from harness.metadata import parse_yaml
from harness.telemetry import journal_for, read_events, summaries
from pipelines.common import release
from pipelines.common.health import active, product_health
from pipelines.common.product_layout import STAGES, workspace_file
from pipelines.common.product_runtime import read_publication
from watermark_project.project import compile_plan


def candidate(plan, limit):
    """Bind a fixed input to the release and bound the size before loading it."""
    if plan.duckdb_table:
        from adapters.duckdb_snapshot import Snapshot

        reader = Snapshot(plan.source, plan.duckdb_table, plan.contract["columns"], plan.contract["key"], limit)
        return release.capture(plan.declaration, plan.workspace, reader)
    if plan.source and plan.source.stat().st_size > limit:
        raise ValueError("Snapshot exceeds max_input_bytes")
    return release.capture(plan.declaration, plan.workspace, plan.source)


def previous(data, name):
    """Rollback follows actual activations, including reactivations of old packages."""
    catalog = data / release.CATALOG
    if not catalog.exists():
        raise ValueError("No previous release")
    dag = name + "_raw"
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT previous FROM activations WHERE dag=? AND release_id=? ORDER BY rowid DESC LIMIT 1",
            (dag, release.active_id(db, dag)),
        ).fetchone()
        if not row or not row[0]:
            raise ValueError("No previous release")
        return release.package(db, dag, row[0])


def interface(manifest):
    """Preserve the interpretation of existing rows, checkpoints and consumer columns."""
    contract = release.validate_manifest(manifest)
    layers = [parse_yaml(manifest["files"][f"pipelines/{s}/{contract['id']}/layer.yaml"]) for s in STAGES]
    output = contract["output"]
    return (
        manifest.get("input_mode"),
        contract["source"],
        contract["key"],
        contract.get("corrections"),
        list(contract["columns"].items()),
        list(output["columns"].items()),
        output["key"],
        [layer.get("schema") for layer in layers],
        layers[0].get("source_control"),
        layers[0].get("outbox"),
        pipeline_tags(contract)["contains_pii"],
    )


def confirm(data, name, key):
    """Only a fresh successful read of this release can satisfy a promotion gate."""
    database = release.product_paths(data)[1]
    state = product_health(data, database, name)
    report, feed = state["report"], state["feed"]
    if (
        state["active"] != key
        or not report
        or state["report_error"]
        or report["release_id"] != key
        or ("coverage" in report and (not feed or feed.get("report_status") != "confirmed"))
        or state["incidents"]
        or not read_publication(database, name, report)
    ):
        raise ValueError("Expected a confirmed report of this exact release with no open incidents")
    return report


def verify_target(data, plan, limit):
    """Match the current candidate to a verified and visible delivery at this target."""
    body, _ = candidate(plan, limit)
    key = release.digest(body)
    report = confirm(data, plan.name, key)
    return dict(passed=True, environment=data.name, release_id=key, run=report["run"], rows=report["row_count"])


def deploy(data, name, package, limit, *, dry_run=False, approve=None):
    """Apply target-specific gates before publishing the exact independently verified bytes."""
    body, source = package
    key = release.digest(body)
    manifest = json.loads(body)
    contract = release.validate_manifest(manifest)
    if len(source) > limit:
        raise ValueError("Snapshot exceeds max_input_bytes")
    current, old = active(data, name)
    if old and interface(old) != interface(manifest):
        raise ValueError("Incompatible contract. Migrate existing data or use a new pipeline name")
    result = dict(release_id=key, previous=current, environment=data.name, dry_run=dry_run)
    if dry_run:
        return result
    if data.name == "production":
        if approve != key:
            raise ValueError(f"Production requires --approve {key}")
        tags = pipeline_tags(contract)
        if not tags["owner"] or tags["contains_pii"] is not False or not contract.get("sla"):
            raise ValueError("Production requires ownership, an SLA and reviewed non-PII columns")
        confirm(data.parent / "staging", name, key)
    if manifest.get("input_mode") == "sqlite_outbox":
        path = workspace_file(data, "sources/" + manifest["input_name"])
        if not path.exists():
            raise ValueError(f"Provision the SQLite outbox at {path}")
    release.publish(data, name + "_raw", body, source)
    return result


def run(data, name, *, run_id=None, interval=None):
    """Execute the active release or resume a pinned run without changing its input."""
    key, manifest = active(data, name)
    if not key:
        raise ValueError("Deploy this pipeline first")
    if manifest.get("input_mode") == "watched_file" and not interval:
        raise ValueError("Supply --interval-end with an aware timestamp for watched inputs")
    raw = run_id or "manual_" + uuid4().hex
    try:
        token = release.run_product(data, name, "raw", raw, 1, interval_end=interval, scheduled=False)
        for stage in STAGES[1:]:
            release.run_product(data, name, stage, "watermark__" + token["delivery"], 1, token, scheduled=False)
    except Exception as exc:
        raise ValueError(f"Run {raw} failed. Retry with --run-id {raw}. {type(exc).__name__}: {exc}") from exc
    return dict(token, environment=data.name, database=str(release.product_paths(data)[1]))


def logs(data, name, run_id=None):
    """Restrict delivery events to this pipeline and optionally one warehouse run."""
    database = release.product_paths(data)[1]
    return read_events(journal_for(database), pipeline=name, run=run_id, limit=5)


def status(root, data, name, limit):
    """Report deployed evidence even when the author has broken or removed a file."""
    state = product_health(data, release.product_paths(data)[1], name)
    runs = summaries(logs(data, name))
    reconcile_publication(release.product_paths(data)[1], runs)
    state.update(pipeline=name, environment=data.name, latest=runs[0] if runs else None)
    try:
        plan = compile_plan(root, name)
        state.update(revision=plan.workspace.name, verified=plan.verified())
        body, _ = candidate(plan, limit)
        state.update(candidate=release.digest(body), changed=release.digest(body) != state["active"])
    except (ValueError, OSError) as exc:
        state.update(changed=True, author_error=str(exc))
    return state


def compatible_release(data, name, previous_key):
    """Permit a changed input digest only when all verified model bytes match."""
    key, current = active(data, name)
    if not key:
        raise ValueError("No active physical release")
    if key == previous_key:
        return key
    with closing(sqlite3.connect((data / release.CATALOG).as_uri() + "?mode=ro", uri=True)) as db:
        body, _ = release.package(db, name + "_raw", previous_key)
    old = json.loads(body)
    old.pop("input_sha256")
    current.pop("input_sha256")
    if old != current:
        raise ValueError("Physical model changed. Review and redeploy semantic product")
    return key
