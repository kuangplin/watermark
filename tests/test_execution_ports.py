"""Exercise the delivery policy using in-memory ports and the standard library."""
from contextlib import contextmanager
import unittest

from factory_core.execution import ModelPlan, RawCounts, TrustedCounts, execute_delivery


class RecordingWarehouse:
    def __init__(self, events):
        self.events = events
        self.pending = False

    def plan(self):
        self.events.append("planned")
        return ModelPlan("r1", "trusted-model", "refined-model", "published-model")

    @contextmanager
    def session(self):
        try:
            yield self
        finally:
            if self.pending:
                self.events.append("discard publication")
            self.events.append("close")

    def retain(self, run_id, source_name, payload):
        self.events.append(("retained", run_id, source_name, payload))

    def append_raw(self, rows):
        self.events.append(("raw", list(rows)))
        return RawCounts(2, 4)

    def begin_publication(self):
        self.pending = True
        self.events.append("begin publication")

    def build_trusted(self, model):
        self.events.append(model)
        return TrustedCounts(2, 2)

    def build_refined(self, model):
        self.events.append(model)
        return 1

    def stage_publication(self, model, run_id):
        self.events.append((model, run_id))
        return 1

    def commit_publication(self):
        self.events.append("commit")
        self.pending = False


class RecordingSource:
    name = "capture"

    def __init__(self, events):
        self.events = events

    def capture(self):
        self.events.append("capture")
        return b"data"

    def rows(self, payload):
        self.events.append(("decode", payload))
        yield (1,)
        yield (2,)


class RecordingTrace:
    id = "run-1"

    def __init__(self):
        self.stages = {}
        self.events = []

    @contextmanager
    def step(self, name):
        self.stages[name] = {}
        yield self.stages[name]

    def mark(self, event, **facts):
        self.events.append((event, facts))


class ExecutionPortTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.warehouse = RecordingWarehouse(self.events)
        self.source = RecordingSource(self.events)
        self.trace = RecordingTrace()

    def test_independent_stage_order_and_transaction_boundary(self):
        run = execute_delivery(self.source, self.warehouse, self.trace,
                               before_commit=lambda: self.events.append("before commit"))
        self.assertEqual(run, self.trace.id)
        self.assertEqual(self.events, [
            "planned", "capture", ("retained", run, "capture", b"data"), ("decode", b"data"),
            ("raw", [(1,), (2,)]), "begin publication", "trusted-model", "refined-model",
            ("published-model", run), "before commit", "commit", "close",
        ])
        self.assertEqual(self.trace.stages, {
            "plan": {"model_revision": "r1"}, "land": {"source_bytes": 4, "retained": True},
            "raw": {"delivery_rows": 2, "total_raw_rows": 4},
            "trusted": {"expected_rows": 2, "actual_rows": 2, "replayed_rows_across_deliveries": 2},
            "refined": {"actual_rows": 1}, "publish": {"actual_rows": 1},
        })
        self.assertEqual(self.trace.events, [("finished", {"publication": "committed"})])

    def test_interruption_before_commit_leaves_publication_uncommitted(self):
        def interrupt():
            raise RuntimeError("interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted") as caught:
            execute_delivery(self.source, self.warehouse, self.trace, before_commit=interrupt)
        self.assertEqual(caught.exception.pipeline_run, self.trace.id)
        self.assertEqual(self.events[-3:], [("published-model", self.trace.id), "discard publication", "close"])
        self.assertNotIn("commit", self.events)
        self.assertEqual(self.trace.events, [("failed", {"publication": "not_committed", "error_type": "RuntimeError"})])
