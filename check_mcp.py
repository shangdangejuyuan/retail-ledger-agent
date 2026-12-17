"""Smoke-test a real stdio client/server exchange from a source checkout."""

import asyncio
import json
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run():
    inputs = [sys.argv[1] if len(sys.argv) > 1 else "ledger.sqlite"]
    with tempfile.TemporaryDirectory():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "retail_ledger", *["serve", *inputs]],
            env={"PYTHONUTF8": "1"},
        )
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            init = await client.initialize()
            names = [t.name for t in (await client.list_tools()).tools]
            if names != ["ask_retail"]:
                raise ValueError(names)
            response = await client.call_tool(
                names[0], {"question": "2011-11 净销售额 为什么变化"}
            )
            if response.isError:
                raise RuntimeError(response.content)
            data = response.structuredContent or json.loads(response.content[0].text)
            if data["status"] != "ok" or sum(data["bridge"].values()) != data["delta"]:
                raise ValueError("Expected the full UCI ledger")
            print(
                json.dumps(
                    dict(protocol=init.protocolVersion, tools=names, result=data),
                    ensure_ascii=False,
                    indent=2,
                )
            )


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run(), timeout=60))
