# Step 3: the same conversation with the SDK. The SDK writes the JSON for us.
import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

HERE = Path(__file__).parent
SERVER = StdioServerParameters(command=sys.executable, args=[str(HERE / "code1_basic_server.py")])


async def main():
    # Entering the block starts the server. Leaving it stops the server.
    async with Client(SERVER) as client:
        print("Protocol version:", client.protocol_version)

        for tool in (await client.list_tools()).tools:
            print("Tool:", tool.name, tool.input_schema)

        result = await client.call_tool("square_root", {"number": 14.5232})
        print("Result:", result.content[0].text, "| structured:", result.structured_content)

        failed = await client.call_tool("square_root", {"number": -4})
        print("Failed:", failed.is_error, "|", failed.content[0].text)

        policy = await client.read_resource("policy://refunds")
        print("Resource:", policy.contents[0].text)

        prompt = await client.get_prompt("polite_reply", {"customer": "Asha", "issue": "a late refund"})
        print("Prompt:", prompt.messages[0].content.text)


if __name__ == "__main__":
    asyncio.run(main())
