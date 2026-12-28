# A Python client that calls the TypeScript server. MCP hides the language.
import asyncio
from pathlib import Path

from mcp import Client, StdioServerParameters

HERE = Path(__file__).parent
SERVER = StdioServerParameters(command="node", args=[str(HERE / "code10_server.ts")])


async def main():
    async with Client(SERVER) as client:
        print("Tools:", [t.name for t in (await client.list_tools()).tools])
        good = await client.call_tool("add_gst", {"amount": 9900, "category": "standard"})
        print("Result:", good.structured_content)
        bad = await client.call_tool("add_gst", {"amount": -5, "category": "standard"})
        print("Bad input:", bad.is_error, "|", bad.content[0].text[:150])


if __name__ == "__main__":
    asyncio.run(main())
