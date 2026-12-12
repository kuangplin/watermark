"""Read the active revision and the visible report independently for CLI and Console."""

from contextlib import closing
import json
import sqlite3

import duckdb

from adapters.duckdb_analytics import connect, count_rows, quote
from adapters.publication import visible_report
from harness.contracts import pipeline_tags
from pipelines.common import incremental, release
from pipelines.common.sla_monitor import status_page


def active(data, name):
    """Resolve one active product without reading other pipelines or source payloads."""
    catalog = data / release.CATALOG
    if not catalog.exists():
        return None, None
    with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT id,manifest,receipt FROM active JOIN releases ON id=release_id WHERE dag=?", (name + "_raw",)
        ).fetchone()
    if not row:
        return None, None
    key, body, receipt = row
    release.check_receipt(key, receipt)
    manifest = json.loads(body)
    if release.digest(body) != key or manifest["pipeline"] != name:
        raise ValueError("Active release integrity check failed")
    return key, manifest


def report_state(reader, name):
    """Measure how much of the captured history the visible report actually includes."""
    reader.begin()
    if not reader.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema='watermark_state' AND table_name='stages'"
    ).fetchone():
        return None, None, None, None
    # Binding precedes parsing. A rejected raw capture has no stage receipt.
    generation, published = reader.execute(
        """SELECT max(d.generation), max(s.generation)
           FROM watermark_state.deliveries d
           LEFT JOIN watermark_state.stages s ON s.run_id=d.run_id AND s.stage='refined'
           WHERE d.product=?""",
        [name],
    ).fetchall()[0]
    report = visible_report(reader, name)
    issue = None
    if report:
        if generation != published:
            issue = "A newer capture has no published report."
        else:
            # An older run can finish raw after a newer run froze its input.
            snapshot = "watermark_state." + quote("raw_" + report["run"])
            if count_rows(reader, snapshot) != count_rows(reader, "main." + quote("raw_" + name)):
                issue = "Raw history changed after this report's snapshot. Run a new delivery."
    return generation, published, report, issue


def product_health(data, database, name):
    """Keep capture, publication, read confirmation and open deadlines distinct."""
    key, manifest = active(data, name) if data else (None, None)
    report = generation = report_generation = issue = None
    if database.exists() and key:
        try:
            with connect(database, read_only=True) as reader:
                generation, report_generation, report, issue = report_state(reader, name)
        except (ValueError, OSError, duckdb.Error):
            issue = "Unconfirmed publication. Check the warehouse and publication marker."
    feed = incremental.incremental_status(database, name)
    return dict(
        active=key,
        governance=pipeline_tags(release.validate_manifest(manifest)) if manifest else None,
        generation=generation,
        report=report,
        report_error=issue,
        report_generation=report_generation,
        feed=feed if feed["status"] != "never_polled" else None,
        incidents=status_page(data, product=name)["rows"],
    )
