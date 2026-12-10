"""Composition root for local deliveries and compatibility facade for CLI/verifier callers."""
from pathlib import Path

from adapters import LocalDelivery
from adapters.duckdb_analytics import DuckDBWarehouse, connect, load_queries, model_guidance, reconcile_publication
from factory_core.execution import QualityError, execute_delivery
from harness.telemetry import DeliveryTrace

ROOT = Path(__file__).resolve().parents[1]
__all__ = ["ROOT", "QualityError", "connect", "load_queries", "model_guidance", "reconcile_publication", "run_delivery"]


def run_delivery(db, source, candidate, contract, before_commit=None):
    return execute_delivery(LocalDelivery(source, contract), DuckDBWarehouse(db, candidate, contract),
                            DeliveryTrace(db, source, pipeline=contract.get("id")), before_commit)
