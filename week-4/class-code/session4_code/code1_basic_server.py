# Step 1: the smallest useful MCP server.
# It offers one of each: a tool, a resource and a prompt.
# Setup (once):  pip install -r requirements.txt
# Try it:        npx @modelcontextprotocol/inspector python code1_basic_server.py
import logging
import math

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

# Over stdio, stdout belongs to the protocol. Log to stderr. Never use print() here.
logging.basicConfig(level=logging.WARNING)

mcp = MCPServer("basic-demo", version="1.0.0")


@mcp.tool()
def square_root(number: float) -> float:
    """Return the square root of a number. Use this instead of guessing.

    Args:
        number: A number that is zero or greater, for example 14.5232
    """
    if number < 0:
        raise ToolError("number must be zero or greater. Send a non-negative number.")
    return math.sqrt(number)


@mcp.resource("policy://refunds")
def refund_policy() -> str:
    """The refund policy that support staff follow."""
    return "Refunds are allowed within 30 days of the invoice date. Above Rs 10,000 a manager must approve."


@mcp.prompt()
def polite_reply(customer: str, issue: str) -> str:
    """A reusable template for a reply to a customer."""
    return f"Write a short, polite reply to {customer} about this issue: {issue}. Offer one clear next step."


if __name__ == "__main__":
    mcp.run(transport="stdio")
