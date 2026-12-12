"""A loopback-only consumer of the confirmed, non-identifying Store Returns report."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from secrets import compare_digest
import sqlite3

from adapters.publication import visible_report
from adapters.duckdb_analytics import connect
from pipelines.common.incremental import incremental_status
from pipelines.common.records import report_digest
from pipelines.common.release import CATALOG, check_receipt, digest, product_paths

COLUMNS = ("store", "product", "total_units")


def read_report(data, expected_run=None):
    """Refuse stale, changed, unclassified or unapproved versions before returning any rows."""
    _, warehouse = product_paths(data)
    feed = incremental_status(warehouse, "store_returns")
    if feed.get("report_status") != "confirmed":
        raise ValueError("Report pending or source unavailable")
    cutoff = datetime.fromisoformat(feed["observed_at"])
    if datetime.now(timezone.utc) - cutoff > timedelta(minutes=75):
        raise ValueError("Last confirmed source poll is stale")
    run = feed["confirmed_run"]
    if expected_run and run != expected_run:
        raise ValueError("Requested report version is no longer current")
    release = feed["confirmed_release"]
    with closing(sqlite3.connect((data / CATALOG).resolve().as_uri() + "?mode=ro", uri=True)) as catalog:
        active = catalog.execute(
            """SELECT manifest,receipt FROM releases r JOIN active a ON a.release_id=r.id
            WHERE a.dag='store_returns_raw' AND r.id=?""",
            (release,),
        ).fetchone()
        if not active or digest(active[0]) != release:
            raise ValueError("Inactive or unverified report release")
        check_receipt(release, active[1])
    with connect(warehouse, read_only=True) as reader:
        reader.begin()
        receipt = visible_report(reader, "store_returns")
        if not receipt or receipt["run"] != run or receipt["release_id"] != release:
            raise ValueError("Report version changed during read")
        if any(receipt.get("column_pii", {}).get(c) != "non_pii" for c in COLUMNS):
            raise ValueError("Report fields require review")
        rows = reader.execute("""SELECT store,product,total_units FROM main.refined_store_returns
            ORDER BY store,product""").fetchall()
        if report_digest(rows) != receipt["coverage"].get("expected_report_sha256"):
            raise ValueError("Report failed source reconciliation")
    return dict(
        run=run,
        release=release,
        checkpoint=feed["confirmed_checkpoint"],
        source_observed_at=feed["observed_at"],
        confirmed_at=feed["confirmed_at"],
        columns=list(COLUMNS),
        rows=[list(row) for row in rows],
    )


def server(data, token, port):
    """Bind one fixed report route. Keep the administrator console out of this listener."""
    if len(token) < 32 or not token.isascii() or not token.isalnum():
        raise ValueError("Set WATERMARK_RETURNS_TOKEN to a random hexadecimal secret of at least 32 characters")

    class ReportHandler(BaseHTTPRequestHandler):
        """Check the bearer credential before reading any local state."""

        def do_GET(self):
            """Return only the current report, with generic errors and no caching."""
            supplied = self.headers.get_all("Authorization", [])
            if len(supplied) != 1 or not compare_digest(supplied[0].encode(), ("Bearer " + token).encode()):
                self.reply(401, {"error": "Unauthorized"})
            elif self.path != "/returns":
                self.reply(404, {"error": "Unknown route"})
            else:
                try:
                    report = read_report(data)
                except Exception:
                    self.reply(503, {"error": "Confirmed report unavailable"})
                else:
                    self.reply(200, report)

        def reply(self, code, message):
            """Send JSON and record the status without retaining credentials or request text."""
            payload = json.dumps(message).encode()
            self.send_response_only(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            self.log_message("Store Returns read %d", code)

    return HTTPServer(("127.0.0.1", port), ReportHandler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--port", type=int, default=58176)
    args = parser.parse_args()
    with server(args.data.resolve(), os.environ.pop("WATERMARK_RETURNS_TOKEN", ""), args.port) as listener:
        listener.serve_forever()
