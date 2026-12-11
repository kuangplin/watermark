"""Run raw, trusted and refined in order for both local ingestion and acceptance tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pathlib import Path
from uuid import UUID, uuid4

from adapters import UpstreamInput
from adapters.duckdb_analytics import connect, model_guidance, reconcile_publication
from harness.contracts import modules, validate_dependencies
from harness.telemetry import fingerprint

ROOT = Path(__file__).resolve().parents[1]
__all__ = ["ROOT", "connect", "load_queries", "model_guidance", "reconcile_publication", "run_delivery"]


def run_delivery(
    db: str | Path,
    source: str | Path | UpstreamInput | None,
    candidate: Path,
    contract: dict[str, Any],
    before_commit: Callable[[], None] | None = None,
    delivery_id: str | None = None,
    *,
    upstream_run: str | None = None,
    fixture: bool = False,
) -> str:
    """Use one delivery ID and one revision across three independently committed stages.

    Supplying the same ID resumes saved work. File inputs default to a new delivery.
    Pinned upstream inputs default to one delivery per upstream run. Only raw opens the source.
    """
    from pipelines.common.product_runtime import run_stage

    if upstream_run is not None:
        if source is not None or fixture or contract["source"]["kind"] != "pipeline":
            raise ValueError("Supply an upstream run only for a pipeline source, without a local input")
        try:
            upstream_run = str(UUID(upstream_run))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Upstream run must be a UUID") from exc
        validate_dependencies(candidate, contract)
        source = UpstreamInput(upstream_run)
        delivery_id = delivery_id or f"upstream:{upstream_run}"
    elif contract["source"]["kind"] == "pipeline" and not fixture:
        raise ValueError("Pipeline inputs require an explicit upstream run")
    delivery = delivery_id or str(uuid4())
    release = product_revision(candidate, contract)
    run_stage(
        candidate,
        contract,
        db,
        "raw",
        delivery,
        release,
        source=source,
        fixture=fixture,
    )
    run_stage(candidate, contract, db, "trusted", delivery, release)
    result = run_stage(candidate, contract, db, "refined", delivery, release, before_commit=before_commit)
    return result["run"]


def product_revision(candidate: Path, contract: dict[str, Any]) -> str:
    """Bind locally executed stages to the exact approved contract order and product files."""
    from pipelines.common.product_layout import read_files

    files = read_files(candidate, contract)
    files.update({path: (Path(candidate) / path).read_text() for path in modules(contract).values()})
    return fingerprint(
        {
            **files,
            "input_order": list(contract["columns"]),
            "output_order": list(contract["output"]["columns"]),
            "contract": contract,
        }
    )


def load_queries(candidate: str | Path, contract: dict[str, Any]) -> dict[str, str]:
    """Return the compiled downstream models for callers of the public harness API."""
    from pipelines.common.product_layout import STAGES, read_files
    from pipelines.common.product_runtime import compile_stage_sql

    root = Path(candidate).resolve()
    read_files(root, contract)
    models = {}
    for stage in STAGES:
        _, model, _, _ = compile_stage_sql(root, contract, stage)
        if stage != "raw":
            models[f"{stage}_{contract['id']}"] = model
    return models
