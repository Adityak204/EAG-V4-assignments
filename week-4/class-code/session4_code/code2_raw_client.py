# Step 2: talk to the server by hand. No MCP library on this side.
# We start the server as a child process and write JSON, one message per line.
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent

# Every request says which protocol version we speak and who we are.
META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "raw-client", "version": "1.0.0"},
    "io.modelcontextprotocol/clientCapabilities": {},
}

server = subprocess.Popen(
    [sys.executable, str(HERE / "code1_basic_server.py")],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
    encoding="utf-8",
)


def send(request_id: int, method: str, **params) -> dict:
    """Write one JSON-RPC request, then read the reply that has the same id."""
    request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": {**params, "_meta": META}}
    print(f"\n--> {method}  {json.dumps(params)}")
    server.stdin.write(json.dumps(request) + "\n")
    server.stdin.flush()
    for line in server.stdout:
        reply = json.loads(line)
        if reply.get("id") == request_id:
            print("<--", json.dumps(reply.get("result", reply.get("error")), indent=2))
            return reply
    raise RuntimeError("The server closed the connection.")


try:
    send(1, "server/discover")                                                      # who are you?
    send(2, "tools/list")                                                           # what can you do?
    send(3, "tools/call", name="square_root", arguments={"number": 14.5232})        # do it
    send(4, "tools/call", name="square_root", arguments={"number": -4})             # the tool fails: isError
    send(5, "tools/fly")                                                            # no such method: a protocol error
finally:
    server.stdin.close()  # closing stdin tells a stdio server to stop
    server.wait(timeout=10)
