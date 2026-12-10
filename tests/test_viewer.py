"""Check console inspection APIs against a minimal workspace and warehouse."""

from __future__ import annotations

import json
import tempfile
import unittest
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import duckdb

from harness.telemetry import DeliveryTrace
from watermark_console.server import Handler, Watermark, viewer_revision


class WatermarkTests(unittest.TestCase):
    """Exercise viewer path validation, table queries and execution evidence."""

    def setUp(self) -> None:
        """Create a sample refined model and bind the viewer to its workspace."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        (root / "pipelines/refined/sample").mkdir(parents=True)
        sql = root / "pipelines/refined/sample/transform.sql"
        sql.write_text("SELECT 1")
        with patch.dict("os.environ", PIPE_STATE_DIR=str(root / "state")):
            self.viewer = Watermark(root, root / "sample.duckdb")

    def test_watermark_redirect_preserves_file_and_plan_and_serves_current_revision(
        self,
    ) -> None:
        """Carry file and plan selections across the redirect and serve assets for the current revision."""
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, watermark=self.viewer)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                self.addCleanup(client.close)
                query = "?file=contracts%2Fdemo%2Fcontract.yaml&plan=demo"
                for old in ("/", "/repo-explorer.html"):
                    client.request("GET", old + query)
                    response = client.getresponse()
                    self.assertEqual(response.status, 307)
                    self.assertEqual(response.getheader("Location"), "/watermark" + query)
                    response.read()
                client.request("GET", "/watermark" + query)
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn(viewer_revision().encode(), response.read())
            finally:
                server.shutdown()
                thread.join()

    def test_discovers_new_checkout_files(self) -> None:
        """List new uncommitted files and remove disappeared entries on the next poll."""
        import subprocess

        with (
            tempfile.TemporaryDirectory() as temp,
            patch("watermark_console.server.ROOT", Path(temp).resolve()),
        ):
            root = Path(temp).resolve()
            subprocess.run(["git", "init", "-q", temp], check=True)
            (root / ".gitignore").write_text("local.cache\n")
            (root / "local.cache").touch()
            self.assertEqual(self.viewer.tree("")[0]["path"], "pipelines")
            (root / "new-tool").mkdir()
            source = root / "new-tool" / "extension.xyz"
            source.write_text("new source")
            self.assertIn({"path": "new-tool", "folder": True}, self.viewer.tree(""))
            self.assertEqual(self.viewer.source("new-tool/extension.xyz").read_text(), "new source")
            with self.assertRaises(ValueError):
                self.viewer.source("local.cache")
            source.unlink()
            self.assertNotIn("new-tool", [entry["path"] for entry in self.viewer.tree("")])

    def test_projection_and_read_only_table_pages(self) -> None:
        """Page warehouse rows without creating a database and restrict browsing to visible paths."""
        self.assertFalse(self.viewer.tables("", 0)["tables"])
        self.assertFalse(self.viewer.database.exists())
        self.assertIn({"path": "pipelines", "folder": True}, self.viewer.tree(""))
        self.assertEqual(
            self.viewer.source("pipelines/refined/sample/transform.sql").read_text(),
            "SELECT 1",
        )
        with self.assertRaises(ValueError):
            self.viewer.source("pipelines/../README.md")
        with duckdb.connect(str(self.viewer.database)) as con:
            con.execute("CREATE TABLE refined_sample AS SELECT range AS id FROM range(41)")
        first = self.viewer.tables("", 0)
        self.assertEqual(first["table"], "refined_sample")
        self.assertEqual(len(first["rows"]), 40)
        self.assertTrue(first["more"])
        self.assertFalse(self.viewer.tables(first["table"], 40)["more"])
        with self.assertRaises(ValueError):
            self.viewer.tables("unknown", 0)

    def test_deliveries_have_their_own_timeline(self) -> None:
        """Return only events associated with the selected delivery identity."""
        self.assertEqual(self.viewer.deliveries("")["runs"], [])
        for pipeline in ("sample", "other"):
            trace = DeliveryTrace(self.viewer.database, Path("input.csv"), pipeline)
            trace.mark("finished", publication="committed")
        result = self.viewer.deliveries(trace.id)
        self.assertEqual(len(result["runs"]), 2)
        self.assertEqual({e["run"] for e in result["events"]}, {trace.id})
        self.assertEqual(json.loads(json.dumps(result))["events"][-1]["publication"], "committed")

    def test_pinned_delivery_shows_product_scoped_latest_feed_health(self) -> None:
        """Attach current feed health for the selected delivery's own product."""
        trace = DeliveryTrace(self.viewer.database, Path("input.sqlite"), "returns")
        trace.mark("finished", publication="committed")
        with patch(
            "pipelines.common.incremental.incremental_status",
            return_value={"checkpoint": 7, "status": "empty"},
        ) as read:
            self.assertEqual(self.viewer.deliveries(trace.id)["feed"]["checkpoint"], 7)
            read.assert_called_once_with(self.viewer.database, "returns")


class OutlineTests(unittest.TestCase):
    """Protect source navigation for methods and nested declarations."""

    def test_nested_symbols(self) -> None:
        """Map real declarations to their source lines while ignoring quoted Python."""
        from watermark_console.server import source_outline

        source = 'class Store:\n    async def poll(self):\n        """def pretend(): pass"""\n'
        self.assertEqual(source_outline(source), [("Store", 1, 0), ("poll", 2, 1)])
