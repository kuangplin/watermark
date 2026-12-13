"""Prove that terminal and HTTP clients share the same parameter checks."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from contextlib import redirect_stdout
from http.client import HTTPConnection
from http.server import HTTPServer
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Any
from unittest import TestCase
from unittest.mock import patch

from meridian import course
from meridian.__main__ import main
from meridian.build import Record, publish
from meridian.graph import compare, virtual
from meridian.runtime import Store


class ToolTests(TestCase):
    """Keep client trust boundaries runnable with no production credentials."""

    def setUp(self) -> None:
        """Use a disposable exercise and an explicitly chosen learner."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_cli(self, *args: str) -> Record:
        """Check argument parsing and JSON encoding just as a stdio caller would."""
        out = StringIO()
        with (
            patch.object(sys, "argv", ["meridian", "--root", str(self.root), *args]),
            redirect_stdout(out),
        ):
            main()
        response: Record = json.loads(out.getvalue())
        return response

    def test_commands(self) -> None:
        """Test seed, metric parameters, malformed requests and CLI failures."""
        self.assertEqual(self.run_cli("seed")["project"], str(self.root.resolve()))
        self.assertEqual(
            self.run_cli("metric", "net_sales", "--group", "week_id", "--filter", "channel=Online")[
                "rows"
            ],
            [["W1", 210], ["W2", 100]],
        )
        for flags in (
            ["--filter", "channel"],
            ["--filter", "channel=Online", "--filter", "channel=Store"],
        ):
            with self.assertRaises(ValueError):
                self.run_cli("metric", "net_sales", *flags)
        with patch.object(sys, "stdin", StringIO('{"action":"ask","question":"net sales"}')):
            self.assertEqual(self.run_cli("tool")["answer"]["rows"], [[665]])
        with (
            patch("meridian.benchmark.evaluate", return_value={"failed": ["drift"]}),
            self.assertRaises(ValueError),
        ):
            self.run_cli("benchmark")
        with patch("meridian.benchmark.evaluate", return_value={"failed": []}):
            self.assertFalse(self.run_cli("benchmark")["failed"])
        for name, method in [("build", "build"), ("compile", "compile_project"), ("freeze", "freeze")]:
            with patch("meridian.__main__." + method, return_value={"ok": True}) as called:
                self.run_cli(name)
                called.assert_called_once_with(self.root.resolve())

    def test_workbook(self) -> None:
        """Never let a stale answer key appear in the central README links."""
        with patch.object(course, "GUIDE", self.root / "book.md"), patch.object(sys, "argv", ["course"]):
            with self.assertRaises(SystemExit):
                course.main()
            with patch.object(sys, "argv", ["course", "--write"]):
                course.main()
            course.main()
        self.assertEqual((self.root / "book.md").read_text(), course.GUIDE.read_text())

    def test_doctor(self) -> None:
        """A portable sample still works with neither the framework nor Java installed."""
        with (
            patch("meridian.__main__.RUNTIME", self.root),
            patch("Retail.tools.WM", self.root),
        ):
            report = self.run_cli("doctor")
            self.assertEqual(report["mode"], "Sample replay")
            self.assertTrue(report["checksPassed"])
            self.assertEqual(report["matchingBindings"], 10)
            self.assertEqual(len(report["missingBuildTools"]), 4)
            with patch("meridian.__main__.framework", return_value="/usr/bin/true"):
                self.assertIn("semantic compile", self.run_cli("doctor")["missingBuildTools"][0])

    def test_unconfirmed_delivery_is_never_replaced(self) -> None:
        """An unreadable marker must not cause a second delivery, even after a temporary lock."""
        (self.root / "watermark.yaml").touch()
        (self.root / "pipelines/customers").mkdir(parents=True)
        profile = {"tables": {"customers": {"keys": ["customer_id"], "rows": 3}}}
        plan = {"customers": {"key": "customer_id"}}
        issues: list[Record] = [
            {"report_error": "Unconfirmed publication"},
            {"incidents": [{"kind": "late"}]},
            {"generation": 1},
            {"latest": {"publication": "committed"}},
        ]
        for issue in issues:
            state: Record = dict(active="abc", verified=True, changed=False, report=None)
            state.update(issue)
            with (
                self.subTest(issue=issue),
                patch("meridian.build.products", return_value=plan),
                patch("meridian.build.cli", side_effect=[profile, state, {}, {"rows": 3}]) as tool,
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(ValueError, "Review publication for customers"):
                    publish(self.root)
                self.assertEqual([call.args[1] for call in tool.call_args_list], ["semantic", "status"])

    def test_adoption_guards(self) -> None:
        """Reject missing keys, stale proof, a switched release or a truncated report."""
        plan = {"customers": {"key": "customer_id", "owner": "loyalty"}}
        profile = {"tables": {"customers": {"keys": ["customer_id"], "rows": 3}}}
        proof = {"passed": True, "lineage": {"product_revision": "new"}}
        receipt = {"passed": True, "release_id": "live", "run": "abc", "rows": 3}
        start = [{}, profile, {}, {"revision": "new"}]
        delivered = [*start, proof, {"release_id": "live"}]
        for reason, responses in [
            ("inventory", [{}, {"tables": {}}]),
            ("Missing key", [{}, {"tables": {"customers": {"keys": []}}}]),
            ("Author proof", [*start, {"passed": True, "lineage": {"product_revision": "old"}}]),
            ("Verifier receipt", [*delivered, dict(receipt, passed=False)]),
            ("Verifier receipt", [*delivered, dict(receipt, release_id="switched")]),
            ("row counts", [*delivered, dict(receipt, rows=2)]),
        ]:
            with (
                self.subTest(reason=reason),
                patch("meridian.build.products", return_value=plan),
                patch("meridian.build.cli", side_effect=responses),
                redirect_stdout(StringIO()),
                self.assertRaisesRegex(ValueError, reason),
            ):
                publish(self.root)
        self.assertFalse((self.root / "discovery.json").exists())
        self.assertFalse((self.root / "receipts.json").exists())
        (self.root / "pipelines/customers").mkdir(parents=True)
        status = dict(active="live", verified=True, changed=False, report=receipt)
        with (
            patch("meridian.build.products", return_value=plan),
            patch("meridian.build.cli", side_effect=[{}, profile, status, dict(receipt, run="other")]),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(ValueError, "Verifier receipt"),
        ):
            publish(self.root)

    def test_ontop_protocol(self) -> None:
        """Do not accept a successful process exit as evidence for a graph result."""
        runtime = self.root / "jvm"
        runtime.mkdir()
        (runtime / "ontop").touch()
        store = Store(self.root)
        store.live = True
        with patch("meridian.graph.RUNTIME", runtime):
            with self.assertRaisesRegex(ValueError, "Java"):
                virtual(store)
            (runtime / "jdk-test/Contents/Home").mkdir(parents=True)
            for code, log, reason in [
                (0, "Could not set lock", "busy"),
                (1, "invalid file", "no usable CSV"),
                (0, "nothing", "no usable CSV"),
            ]:
                with (
                    patch(
                        "meridian.graph.subprocess.run",
                        return_value=subprocess.CompletedProcess([], code, "", log),
                    ),
                    self.assertRaisesRegex(ValueError, reason),
                ):
                    virtual(store)

            def fake(*args: object, **opts: Any) -> subprocess.CompletedProcess[str]:
                """A CSV with a header but no native query log is insufficient."""
                folder = Path(opts["cwd"])
                self.assertIn(
                    "jdbc.property.duckdb.read_only=true", (folder / "db.properties").read_text()
                )
                (folder / "rows.csv").write_text("row\nA\n")
                return subprocess.CompletedProcess([], 0, "", "")

            with (
                patch("meridian.graph.subprocess.run", side_effect=fake),
                self.assertRaisesRegex(ValueError, "reformulated"),
            ):
                virtual(store)
        store.live = False
        with (
            patch("meridian.graph.read", return_value=dict(bindings=[], revision=store.revision)),
            self.assertRaisesRegex(ValueError, "incomplete"),
        ):
            compare(store)

    def test_http(self) -> None:
        """Use an actual loopback socket for valid, forbidden, malformed and oversized requests."""
        from server import Handler

        store = Store(self.root)
        with (
            patch("server.Store", return_value=store),
            patch.object(Handler, "log_message"),
            HTTPServer(("127.0.0.1", 0), Handler) as server,
        ):
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:

                def post(body: str, host: str = "", mime: str = "application/json") -> tuple[int, str]:
                    """Only the configured listener and its loopback name may submit requests."""
                    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
                    try:
                        headers = {"Content-Type": mime}
                        if host:
                            headers["Host"] = host
                        conn.request("POST", "/api/meridian", body, headers=headers)
                        response = conn.getresponse()
                        return response.status, response.read().decode()
                    finally:
                        conn.close()

                status, body = post('{"action":"metric","name":"units"}')
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["rows"], [[8]])
                self.assertEqual(post("{}", "example.test")[0], 403)
                self.assertEqual(post("{}", "localhost:1")[0], 403)
                self.assertEqual(post("{}", mime="text/plain")[0], 403)
                self.assertEqual(post("x" * 32100)[0], 413)
                self.assertIn("error", json.loads(post('{"action":"ask","sql":"SELECT 1"}')[1]))
                self.assertIn(
                    "Only analyst",
                    json.loads(
                        post('{"action":"desk","command":"discover","expected":0,"role":"executive"}')[1]
                    )["error"],
                )
                with sqlite3.connect(self.root / "progress.sqlite") as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM decisions").fetchone(), (0,))
            finally:
                server.shutdown()
                thread.join(timeout=5)
