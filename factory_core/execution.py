"""Run one delivery using a source, an analytical warehouse, and a stage journal."""
from dataclasses import dataclass
from typing import Callable, ContextManager, Iterable, Optional, Protocol


class QualityError(ValueError):
    def __init__(self, message, rule="data_quality", **facts):
        super().__init__(message)
        self.diagnostic = {"rule": rule, **facts}


@dataclass(frozen=True)
class ModelPlan:
    revision: str
    trusted: str
    refined: str
    published: str


@dataclass(frozen=True)
class RawCounts:
    delivery: int
    total: int


@dataclass(frozen=True)
class TrustedCounts:
    expected: int
    actual: int


class SourcePort(Protocol):
    """Capture one delivery and decode that same retained payload into typed rows."""
    name: str

    def capture(self) -> bytes: ...
    def rows(self, payload: bytes) -> Iterable[tuple]: ...


class WarehouseSession(Protocol):
    """Close rolls back pending work. Retention and raw ingest are separately durable."""
    def retain(self, run_id: str, source_name: str, payload: bytes) -> None: ...
    def append_raw(self, rows: Iterable[tuple]) -> RawCounts: ...
    def begin_publication(self) -> None: ...
    def build_trusted(self, model: str) -> TrustedCounts: ...
    def build_refined(self, model: str) -> int: ...
    def stage_publication(self, model: str, run_id: str) -> int:
        """Stage the checked output and its transaction marker together."""
        ...
    def commit_publication(self) -> None: ...


class WarehousePort(Protocol):
    def plan(self) -> ModelPlan: ...
    def session(self) -> ContextManager[WarehouseSession]: ...


class TracePort(Protocol):
    id: str

    def step(self, stage: str) -> ContextManager[dict]: ...
    def mark(self, event: str, **facts) -> None: ...


def execute_delivery(source: SourcePort, warehouse: WarehousePort, trace: TracePort,
                     before_commit: Optional[Callable[[], None]] = None) -> str:
    """Keep raw evidence durable and expose all three derived layers in one commit."""
    committed = False
    try:
        with trace.step("plan") as metrics:
            plan = warehouse.plan()
            metrics["model_revision"] = plan.revision
        with warehouse.session() as session:
            with trace.step("land") as metrics:
                payload = source.capture()
                session.retain(trace.id, source.name, payload)
                metrics.update(source_bytes=len(payload), retained=True)
            with trace.step("raw") as metrics:
                raw = session.append_raw(source.rows(payload))
                metrics.update(delivery_rows=raw.delivery, total_raw_rows=raw.total)
            with trace.step("trusted") as metrics:
                session.begin_publication()
                trusted = session.build_trusted(plan.trusted)
                metrics.update(expected_rows=trusted.expected, actual_rows=trusted.actual,
                               replayed_rows_across_deliveries=raw.total-trusted.expected)
            with trace.step("refined") as metrics:
                metrics["actual_rows"] = session.build_refined(plan.refined)
            with trace.step("publish") as metrics:
                metrics["actual_rows"] = session.stage_publication(plan.published, trace.id)
                if before_commit:
                    before_commit()
                session.commit_publication()
                committed = True
        trace.mark("finished", publication="committed")
        return trace.id
    except Exception as exc:
        exc.pipeline_run = trace.id
        trace.mark("failed", publication="committed" if committed else "not_committed",
                   error_type=type(exc).__name__)
        raise
