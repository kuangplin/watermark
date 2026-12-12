"""Exercise the Console's HTTP boundary with disposable logs, sources and build history."""

from contextlib import closing
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import duckdb

from controller import jobs, runner
from harness.telemetry import DeliveryTrace
from pipelines.common import release
from tests.test_acceptance_generic import install_models, packet_contract
from watermark_console import inputs
from watermark_console.server import Handler, Watermark


class ConsoleRoutes(unittest.TestCase):
    """Drive the real request handler without a Docker service or a shared database."""

    def setUp(self) -> None:
        """Isolate each workspace and bind the test server to a free loopback port."""
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        environment = patch.dict(
            "os.environ",
            PIPE_STATE_DIR=str(self.root / "jobs"),
            PIPE_TRACE_DB=str(self.root / "journal.sqlite"),
            WATERMARK_DATA=str(self.root),
            WATERMARK_AIRFLOW_URL="",
            AIRFLOW_HOME=str(self.root),
        )
        environment.start()
        self.addCleanup(environment.stop)
        workspace, database = release.product_paths(self.root)
        self.viewer = Watermark(workspace, database)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, watermark=self.viewer))
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(self.client.close)

    def get(self, route, expected=200, **params):
        """Check status and decode the same response a browser receives."""
        self.client.request("GET", "/api/" + route + "?" + urlencode(params))
        response = self.client.getresponse()
        body = response.read()
        self.assertEqual(response.status, expected, body[:300])
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        return json.loads(body)

    def test_task_log_pages_follow_the_selected_execution(self) -> None:
        """Page across log files while skipping other attempts of this stage."""
        airflow = dict(dag_id="sample_raw", run_id="scheduled_1", task_id="raw", try_number=2)
        context = dict(execution_id="retry", airflow=airflow)
        trace = DeliveryTrace(
            self.viewer.database,
            Path("readings.csv"),
            "sample",
            stage="raw",
            context=context,
        )
        folder = self.root / "logs/dag_id=sample_raw/run_id=scheduled_1"
        stage = folder / "task_id=raw"
        stage.mkdir(parents=True)
        (stage / "attempt=1.log").write_text("wrong attempt")
        (stage / "attempt=2.log").write_bytes(b"x" * 65536)
        trigger = folder / "task_id=trigger_trusted"
        trigger.mkdir()
        (trigger / "attempt=1.log").write_text("triggered")
        (trigger / "attempt=2.log").symlink_to(stage / "attempt=1.log")

        selected = self.get("deliveries", dag_id="sample_raw", dag_run_id="scheduled_1")
        self.assertEqual(selected["run"], trace.id)
        identity = dict(run=trace.id, execution="retry")
        first = self.get("task-logs", **identity)
        self.assertTrue(first["more"])
        self.assertEqual(first["parts"][0]["text"], "x" * 65536)
        second = self.get("task-logs", **identity, offset=first["bytes"])
        self.assertFalse(second["more"])
        self.assertEqual(
            second["parts"],
            [dict(task="trigger_trusted", attempt="attempt=1", text="triggered")],
        )
        self.get("task-logs", 400, run=trace.id, execution="missing")
        self.get("task-logs", 400, **identity, offset=-1)

    def test_build_receipts_survive_a_question_without_a_verification_turn(
        self,
    ) -> None:
        """Keep skipped attempts out of history and never expose full receipt details."""
        self.assertEqual(self.get("builds"), [])
        install_models(self.viewer.workspace, packet_contract("csv"))
        state = self.viewer.state
        job = runner.start(self.viewer.workspace, state, "packets", 2, "Calculate totals")
        jobs.update(state, job, status="needs_input", detail="?" * 700, attempts=1)
        failure = dict(
            passed=False,
            failed="SQL standards",
            checks=[],
            missing_modules=["refined_packets"],
        )
        (state / job / "receipt-0.json").write_text(json.dumps(failure))
        pending = self.get("builds")[0]
        self.assertEqual(len(pending["detail"]), 500)
        self.assertEqual(pending["receipts"][0]["missing"], ["refined_packets"])
        success = dict(passed=True, checks=["approved examples"], private="internal diagnostics")
        (state / job / "receipt-2.json").write_text(json.dumps(success))
        jobs.update(state, job, status="accepted", detail=json.dumps(success), attempts=2)
        accepted = self.get("builds")[0]
        self.assertEqual(accepted["detail"], "")
        self.assertEqual([r["attempt"] for r in accepted["receipts"]], [0, 2])
        self.assertNotIn("internal diagnostics", json.dumps(accepted))

    def test_sqlite_source_switches_from_frozen_snapshot_to_live_outbox(self) -> None:
        """Read the released bytes until the active package explicitly selects a live input."""
        self.assertEqual(self.get("inputs")["sources"], [])
        work = self.viewer.workspace
        install_models(work, packet_contract("sqlite"))
        source = self.root / "sources/packets.sqlite"
        source.parent.mkdir()
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("CREATE TABLE other (id INTEGER)")
            db.execute("CREATE TABLE samples (packet_id, arrival, size_bytes, ok)")
            db.execute("INSERT INTO samples VALUES ('a', '2026-08-03', 17, 1)")
        contract = work / "contracts/packets/contract.yaml"
        release.publish(self.root, "packets_raw", *release.capture(contract, work, source))
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("UPDATE samples SET size_bytes=31")
        snapshot = self.get("inputs", source="product:packets")
        self.assertEqual(snapshot["origin"], "Verified release input")
        self.assertEqual(snapshot["table"], "samples")
        self.assertEqual(snapshot["rows"][0][2], 17)
        release.publish(self.root, "packets_raw", *release.capture(contract, work, None))
        live = self.get("inputs", source="product:packets")
        self.assertEqual(live["origin"], "Current source")
        self.assertEqual(live["rows"][0][2], 31)
        self.get("inputs", 400, source="product:packets", table="missing")

    def test_text_previews_exclude_partial_records(self) -> None:
        """Truncation must never display a fragment as the next complete message."""
        path = self.root / "messages.ndjson"
        self.viewer.sources = (path,)
        path.write_text('{"id":1}\n\n{"id":2}\n')
        with patch.object(inputs, "TEXT_BYTES", 13):
            result = self.get("inputs")
        self.assertEqual(result["rows"], [['{"id":1}']])
        self.assertTrue(result["more"])
        path.write_bytes(b"\xff")
        self.assertIn("unavailable", self.get("inputs")["message"].lower())

    def test_offline_workspace_still_supports_warehouse_and_deadline_inspection(
        self,
    ) -> None:
        """A missing scheduler or warehouse should leave the other inspectors usable."""
        self.assertEqual(self.get("watermark")["database"], self.viewer.database.name)
        self.assertEqual(self.get("airflow"), dict(url="", ready=False, runs=[]))
        self.assertEqual(self.get("sla", product="packets")["rows"], [])
        self.get("sla", 400, limit=0)
        self.assertIn("Waiting", self.get("database")["message"])
        self.viewer.database.parent.mkdir(parents=True, exist_ok=True)
        with duckdb.connect(str(self.viewer.database)) as db:
            db.execute("CREATE TABLE refined_packets AS SELECT 42 AS packet_count")
        self.assertEqual(self.get("database", table="refined_packets")["rows"], [[42]])
        self.get("database", 400, offset=-1)
        self.get("deliveries", 400, dag_id="packets_raw")

    def test_source_outline_and_cache_follow_workspace_edits(self) -> None:
        """Revalidate the installed file before reusing a cached outline."""
        path = "pipelines/raw/packets/dag.py"
        dag = self.viewer.workspace / path
        dag.parent.mkdir(parents=True)
        dag.write_text("def previous(): pass\n")
        url = "/api/source?" + urlencode(dict(path=path, outline=1))
        with patch.object(self.viewer, "checkout_paths", return_value=set()):
            self.assertEqual(
                self.get("tree", path=str(Path(path).parent)),
                [dict(path=path, folder=False)],
            )
            self.client.request("GET", url)
            response = self.client.getresponse()
            self.assertEqual(json.loads(response.read())["symbols"], [["previous", 1, 0]])
            headers = {"If-None-Match": response.getheader("ETag") or ""}
            self.client.request("GET", url, headers=headers)
            cached = self.client.getresponse()
            self.assertEqual(cached.status, 304)
            self.assertEqual(cached.read(), b"")
            dag.write_text("def replacement(): pass\n")
            self.client.request("GET", url, headers=headers)
            changed = self.client.getresponse()
            self.assertEqual(json.loads(changed.read())["symbols"], [["replacement", 1, 0]])
