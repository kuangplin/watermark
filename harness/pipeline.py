"""Composition root for local deliveries and compatibility facade for CLI/verifier callers."""
from pathlib import Path
from uuid import uuid4

from adapters import LocalDelivery
from adapters.duckdb_analytics import DuckDBWarehouse, checked_select, connect, model_guidance, reconcile_publication
from adapters.duckdb_analytics import load_queries as legacy_queries
from factory_core.execution import QualityError, execute_delivery
from harness.contracts import model_inputs, modules
from harness.telemetry import DeliveryTrace, fingerprint

ROOT = Path(__file__).resolve().parents[1]
__all__ = ["ROOT", "QualityError", "connect", "load_queries", "model_guidance", "reconcile_publication", "run_delivery"]


def load_queries(candidate, contract):
    """Check declared layer files and compile transformations against approved predecessors."""
    if contract["version"] == 1:
        return legacy_queries(candidate, contract)
    from harness.product_layout import read_files
    read_files(candidate, contract)
    paths = modules(contract)
    return {output: checked_select((Path(candidate) / paths[output]).read_text(), output, predecessor)
            for output, predecessor in model_inputs(contract).items()}


def product_revision(candidate, contract):
    """Bind locally executed stages to the exact approved contract order and product files."""
    from harness.product_layout import read_files
    files = read_files(candidate, contract)
    files.update({path: (Path(candidate) / path).read_text() for path in modules(contract).values()})
    return fingerprint({**files, "input_order": list(contract["columns"]),
                        "output_order": list(contract["output"]["columns"]), "contract": contract})


def run_delivery(db, source, candidate, contract, before_commit=None, delivery_id=None):
    """Execute a local delivery on the same stage interfaces used by the scheduler."""
    if contract["version"] == 2:
        from harness.product_runtime import run_stage
        delivery = delivery_id or str(uuid4())
        release = product_revision(candidate, contract)
        run_stage(candidate, contract, db, "raw", delivery, release, source=source)
        run_stage(candidate, contract, db, "trusted", delivery, release)
        result = run_stage(candidate, contract, db, "refined", delivery, release, before_commit=before_commit)
        return result["run"]
    return execute_delivery(LocalDelivery(source, contract), DuckDBWarehouse(db, candidate, contract),
                            DeliveryTrace(db, source, pipeline=contract.get("id")), before_commit)
