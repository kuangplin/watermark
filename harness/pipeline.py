"""Composition root for local deliveries."""

from pathlib import Path
from uuid import uuid4

from adapters.duckdb_analytics import connect, model_guidance, reconcile_publication
from harness.contracts import modules
from harness.telemetry import fingerprint

ROOT = Path(__file__).resolve().parents[1]
__all__ = ["ROOT", "connect", "load_queries", "model_guidance", "reconcile_publication", "run_delivery"]


def load_queries(candidate, contract):
    """Check declared layer files and compile transformations against approved predecessors."""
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


def product_revision(candidate, contract):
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


def run_delivery(db, source, candidate, contract, before_commit=None, delivery_id=None):
    """Execute a local delivery on the same stage interfaces used by the scheduler."""
    from pipelines.common.product_runtime import run_stage

    delivery = delivery_id or str(uuid4())
    release = product_revision(candidate, contract)
    run_stage(candidate, contract, db, "raw", delivery, release, source=source)
    run_stage(candidate, contract, db, "trusted", delivery, release)
    result = run_stage(candidate, contract, db, "refined", delivery, release, before_commit=before_commit)
    return result["run"]
