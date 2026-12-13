"""Check a real client/server exchange in the separate MCP environment."""

import asyncio
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    """Inspect structured tool results, including two refusal paths."""
    params = StdioServerParameters(command=str(Path(__file__).with_name("mcp.sh").resolve()))
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        tools = {item.name for item in (await client.list_tools()).tools}
        assert tools == {
            "discover_metrics",
            "get_lineage",
            "get_impact",
            "query_metric",
            "ask_retail",
            "verify_totals",
            "compare_graphs",
        }

        async def run(name: str, **args: object) -> dict[str, Any]:
            """Reject transport-level or tool-level errors even when text is present."""
            res = await client.call_tool(name, args)
            assert not res.isError and res.structuredContent is not None, res.content
            return res.structuredContent

        assert len(await run("discover_metrics")) == 39
        assert len((await run("get_lineage", metric="net_sales"))["rows"]) == 15
        assert len((await run("get_impact", product="refunds"))["rows"]) == 28
        assert (await run("query_metric", metric="net_sales", group="week_id"))["rows"] == [
            ["W1", 360],
            ["W2", 305],
        ]
        assert (await run("ask_retail", question="Revenue recently"))["status"] == "Ambiguous"
        assert (await run("verify_totals"))["passed"]
        assert (await run("compare_graphs"))["events"] == {"Friends and Family": 65, "Winter Edit": 35}
        assert (
            await client.call_tool("query_metric", {"metric": "stock_on_hand", "group": "week_id"})
        ).isError
        print(f"All {len(tools)} Meridian tools passed the stdio check.")


if __name__ == "__main__":
    asyncio.run(main())
