"""Exercise the agent over the real stdio protocol."""
import asyncio
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    """Verify discovery, contract, virtual graph and governed answers."""
    params = StdioServerParameters(command=str(Path(__file__).with_name("agent.sh").resolve()))
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            print([tool.name for tool in (await client.list_tools()).tools])
            for name in ("discover_metrics", "explain_metric", "browse_returns", "query_returned_units"):
                result = await client.call_tool(name, {"group_by":"store"} if name=="query_returned_units" else {})
                assert not result.isError, result.content
                print(name, "passed")
            assert result.structuredContent["rows"] == [["Downtown",3],["Uptown",1]]
            denial = await client.call_tool("query_returned_units", {"group_by":"customer"})
            assert denial.isError
            print("unsupported dimension rejected")


asyncio.run(main())
