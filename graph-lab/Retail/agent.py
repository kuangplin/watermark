"""Run deterministic tools against one new scratch project per stdio session."""

from pathlib import Path
from tempfile import TemporaryDirectory
from mcp.server.fastmcp import FastMCP
from tools import call, build_stage

server = FastMCP("Watermark scratch lab")
scratch = TemporaryDirectory(prefix="watermark-retail-")
project = Path(scratch.name)


@server.tool()
def build_retail(stage: str) -> dict[str, object]:
    """Run seed, publish, activate in that order inside the disposable project."""
    return build_stage(project, stage)


@server.tool()
def inspect_retail(
    action: str, product: str = "", metric: str = "", group: str = ""
) -> dict[str, object]:
    """Read the scratch catalog or invoke query, impact, discover, history, explain, ontop."""
    return call(action, product, metric, group, project=project)


server.run(transport="stdio")
