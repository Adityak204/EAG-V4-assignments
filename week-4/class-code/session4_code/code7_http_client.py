# Step 7: the same ticket server over Streamable HTTP, with tokens.
# Terminal 1:  python code4_ticket_server.py --http
# Terminal 2:  python code7_http_client.py
import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = "http://127.0.0.1:8000/mcp"


async def try_as(token: str):
    print(f"\n=== {token} ===")
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers) as http:
        async with Client(streamable_http_client(URL, http_client=http)) as client:
            tickets = await client.call_tool("list_tickets", {"status": "open"})
            print("list_tickets ->", len(tickets.structured_content["result"]), "open tickets")
            new = await client.call_tool("create_ticket", {"customer": "Orbit Fitness", "subject": "Need a copy of INV-2010"})
            print("create_ticket ->", new.content[0].text[:120].replace("\n", " "))


async def main():
    # No token: the HTTP layer refuses. The request never reaches a tool.
    async with httpx2.AsyncClient() as http:
        reply = await http.post(URL, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        print("no token -> HTTP", reply.status_code, reply.headers.get("www-authenticate", "")[:90])
    await try_as("viewer-token")  # may read, may not write
    await try_as("agent-token")   # may read and write


if __name__ == "__main__":
    asyncio.run(main())
