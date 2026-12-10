import json
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import duckdb

from harness.telemetry import DeliveryTrace
from watermark_console.server import Handler, Watermark, viewer_revision


class WatermarkTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        (root / "pipelines/refined").mkdir(parents=True)
        sql = root / "pipelines/refined/sample.sql"
        sql.write_text("SELECT 1")
        with patch.dict("os.environ", PIPE_STATE_DIR=str(root / "state")):
            self.viewer = Watermark(root, root / "sample.duckdb")

    def test_watermark_redirect_preserves_file_and_plan_and_serves_current_revision(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, watermark=self.viewer)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                self.addCleanup(client.close)
                query = "?file=contracts%2Fdemo.json&plan=demo"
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

    def test_projection_and_read_only_table_pages(self):
        self.assertFalse(self.viewer.tables("", 0)["tables"])
        self.assertFalse(self.viewer.database.exists())
        self.assertIn({"path": "pipelines", "folder": True}, self.viewer.tree(""))
        self.assertEqual(self.viewer.source("pipelines/refined/sample.sql").read_text(), "SELECT 1")
        with self.assertRaises(ValueError):
            self.viewer.source("pipelines/../README.md")
        with duckdb.connect(str(self.viewer.database)) as con:
            con.execute("CREATE TABLE published_sample AS SELECT range AS id FROM range(41)")
        first = self.viewer.tables("", 0)
        self.assertEqual(first["table"], "published_sample")
        self.assertEqual(len(first["rows"]), 40)
        self.assertTrue(first["more"])
        self.assertFalse(self.viewer.tables(first["table"], 40)["more"])
        with self.assertRaises(ValueError):
            self.viewer.tables("unknown", 0)

    def test_deliveries_have_their_own_timeline(self):
        self.assertEqual(self.viewer.deliveries("")["runs"], [])
        for pipeline in ("sample", "other"):
            trace = DeliveryTrace(self.viewer.database, Path("input.csv"), pipeline)
            trace.mark("finished", publication="committed")
        result = self.viewer.deliveries(trace.id)
        self.assertEqual(len(result["runs"]), 2)
        self.assertEqual({e["run"] for e in result["events"]}, {trace.id})
        self.assertEqual(json.loads(json.dumps(result))["events"][-1]["publication"], "committed")
