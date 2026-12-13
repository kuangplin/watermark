"""Expose a read-only subset to stdio clients. The agent environment needs no DuckDB driver."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from mcp.server.fastmcp import FastMCP

LAB = Path(__file__).resolve().parents[1]
mcp = FastMCP("Meridian retail")


def run(action: str, **fields: object) -> dict[str, object]:
    """The application validates all tool arguments again in its own interpreter."""
    proc = subprocess.run(
        [LAB / ".venv/bin/python", "-m", "meridian", "tool"],
        cwd=LAB,
        input=json.dumps(dict(action=action, **fields)),
        capture_output=True,
        text=True,
        timeout=90,
    )
    if proc.returncode:
        raise ValueError(proc.stderr.strip())
    response: dict[str, object] = json.loads(proc.stdout)
    return response


@mcp.tool()
def discover_metrics() -> dict[str, object]:
    """List reviewed metrics, business descriptions and available dimensions."""
    response = run("overview")
    catalog = response["catalog"]
    assert isinstance(catalog, dict)
    return {
        key: dict(
            description=value["description"], dimensions=catalog["models"][value["model"]]["dimensions"]
        )
        for key, value in catalog["metrics"].items()
    }


@mcp.tool()
def get_lineage(metric: str) -> dict[str, object]:
    """Follow upstream dependencies of a named metric using the RDF metadata."""
    response = run("lineage", name=metric)
    return {k: response[k] for k in ("metric", "rows", "columns", "sparql")}


@mcp.tool()
def get_impact(product: str) -> dict[str, object]:
    """List metrics, models and owners to review when the specified source product changes."""
    return run("impact", name=product)


@mcp.tool()
def query_metric(
    metric: str, group: str = "", filters: dict[str, str] | None = None
) -> dict[str, object]:
    """Run a checked metric query with comma-separated dimensions and equality filters."""
    response = run("metric", name=metric, group=group, filters=filters or {})
    return {k: response[k] for k in ("columns", "rows", "params", "sql", "revision")}


@mcp.tool()
def ask_retail(question: str) -> dict[str, object]:
    """Ask a supported business question and receive intent, deterministic steps and evidence."""
    return run("ask", question=question)


@mcp.tool()
def verify_totals() -> dict[str, object]:
    """Recheck the active publication against the separate journal and operational controls."""
    evidence = run("checks")
    return {key: evidence[key] for key in ("id", "passed", "controls", "totals")}


@mcp.tool()
def compare_graphs() -> dict[str, object]:
    """Match the recorded Ontop query to the freshly materialized graph."""
    evidence = run("graph")
    return {key: evidence[key] for key in ("sparql", "events", "virtual", "live")}


if __name__ == "__main__":
    mcp.run(transport="stdio")
