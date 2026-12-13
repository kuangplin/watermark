"""Expose only the lab's confirmed returns product via local stdio."""
import json
from pathlib import Path
import subprocess

from mcp.server.fastmcp import FastMCP

server = FastMCP("Watermark Returns")
ROOT = Path(__file__).resolve().parent


def run(action: str, *args: str) -> dict[str, object]:
    """Keep the project and metric fixed, with values passed as argv."""
    result = subprocess.run(
        ["watermark", "semantic", action, "returns_analytics", *args],
        cwd=ROOT / "project", capture_output=True, text=True, timeout=90,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip())
    return json.loads(result.stdout)


@server.tool()
def discover_metrics() -> dict[str, object]:
    """Look up the active metric, business owner and dimensions using SPARQL."""
    return run("discover")


@server.tool()
def explain_metric() -> dict[str, object]:
    """Read the active definition, cases and publication identifiers."""
    return run("explain")


@server.tool()
def query_returned_units(group_by: str = "", filter_by: str = "") -> dict[str, object]:
    """Sum corrected units. Group by store or product. Optional filter such as product=kettle."""
    return run("query", "--metric=returned_units", "--group-by="+group_by, "--filter="+filter_by)


@server.tool()
def browse_returns() -> dict[str, object]:
    """Read up to 100 summary rows as virtual RDF through Ontop."""
    return run("ontop")


if __name__ == "__main__":
    server.run(transport="stdio")
