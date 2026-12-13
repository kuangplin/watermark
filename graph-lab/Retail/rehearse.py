"""Act as a deterministic tool client and compare independent answers to both engines."""

import asyncio, csv, io, json
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from tools import HOME


async def main() -> None:
    async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(HOME / "agent.py")])) as (
        r,
        w,
    ):
        async with ClientSession(r, w) as client:
            await client.initialize()
            log: list[dict[str, object]] = []

            async def tool(name: str, **args: str) -> dict[str, object]:
                result = await client.call_tool(name, args)
                if result.isError or result.structuredContent is None:
                    raise RuntimeError(result.content)
                log.append(dict(tool=name, args=args, output=result.structuredContent))
                print(name, args, flush=True)
                return result.structuredContent

            for stage in ["seed", "publish", "activate"]:
                await tool("build_retail", stage=stage)

            async def read(action: str, **args: str) -> dict[str, object]:
                data = (await tool("inspect_retail", action=action, **args))["data"]
                if not isinstance(data, dict):
                    raise ValueError("Expected data object")
                return data

            catalog = await read("catalog")
            assert isinstance(catalog["shared"], list) and len(catalog["shared"]) == 6
            assert isinstance(catalog["products"], dict)
            for name, expected in [("sales", 270), ("returns", 40), ("inventory", 65)]:
                product = name + "_analytics"
                spec = catalog["products"][product]["spec"]
                query = await read(
                    "query",
                    product=product,
                    metric=spec["metric"],
                    group="store,product",
                )
                virtual = await read("ontop", product=product)
                assert isinstance(virtual["csv"], str)
                rows = sorted(
                    (r["v0"], r["v1"], int(r["v2"])) for r in csv.DictReader(io.StringIO(virtual["csv"]))
                )
                assert list(map(list, rows)) == query["rows"] and virtual["run"] == query["run"]
                assert sum(r[2] for r in rows) == expected
                assert (await read("impact", product=product))["affected"] == [product]
            (HOME / "rehearsal.json").write_text(json.dumps(log, indent=2))
            print("All three products reconciled.")


asyncio.run(main())
