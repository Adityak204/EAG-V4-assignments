# Step 4: an MCP server in front of a company system.
#   python code4_ticket_server.py          -> stdio (a client starts it)
#   python code4_ticket_server.py --http   -> Streamable HTTP on http://127.0.0.1:8000/mcp 
# In another terminal run either of
# (Agent privilege)  npx @modelcontextprotocol/inspector --server-url http://127.0.0.1:8000/mcp --transport http --header "Authorization: Bearer agent-token"
# (Viewer privilege)  npx @modelcontextprotocol/inspector --server-url http://127.0.0.1:8000/mcp --transport http --header "Authorization: Bearer viewer-token"


import logging
import os
import sys
import time
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field

import ticket_api

logging.basicConfig(level=logging.WARNING)
log = logging.getLogger("tickets")

# The credential for the ticketing API. It stays in this process. The model never sees it.
API_TOKEN = os.environ.get("TICKET_API_TOKEN", "demo-api-token")

Status = Literal["open", "waiting", "resolved"]
Priority = Literal["low", "medium", "high"]


class TicketSummary(BaseModel):
    """What list_tickets returns for each ticket. A typed result gives the tool an output schema."""

    id: str
    customer: str
    subject: str
    status: Status
    priority: Priority
    amount: int = Field(description="Amount in rupees")


class Ticket(TicketSummary):
    notes: list[str]


TicketId = Annotated[str, Field(description="Ticket id in the form T-101", pattern=r"^T-\d+$")]

# --- Who is calling? (HTTP only) ---
# Fake tokens for class. In production an authorization server (OAuth 2.1) issues them.
CALLERS = {
    "viewer-token": AccessToken(token="viewer-token", client_id="viewer", scopes=["tickets:read"]),
    "agent-token": AccessToken(token="agent-token", client_id="agent", scopes=["tickets:read", "tickets:write"]),
}


class DemoVerifier:
    async def verify_token(self, token: str) -> AccessToken | None:
        return CALLERS.get(token)


HTTP = "--http" in sys.argv
auth = {}
if HTTP:
    auth = {
        "token_verifier": DemoVerifier(),
        "auth": AuthSettings(
            issuer_url="https://auth.example.com",
            resource_server_url="http://127.0.0.1:8000/mcp",
            required_scopes=["tickets:read"],
            validate_token_resource=False,
        ),
    }

mcp = MCPServer("tickets", version="1.0.0", instructions="Read a ticket before you change it.", **auth)


# --- The two helpers that every tool uses ---
def require(scope: str) -> None:
    """Stop the call if this caller does not have the permission."""
    caller = get_access_token()  # set for HTTP, None for stdio
    scopes = caller.scopes if caller else os.environ.get("TICKET_SCOPES", "tickets:read tickets:write").split()
    if scope not in scopes:
        raise ToolError(f"Permission denied: this connection does not have {scope}. Do not try again. Tell the user.")


def call_api(function, *args, retry: bool):
    """Call the ticketing API and turn its failures into messages the model can act on."""
    attempts = 3 if retry else 1
    for attempt in range(1, attempts + 1):
        try:
            return function(API_TOKEN, *args)
        except ticket_api.ApiDown as e:
            log.warning("ticket API down, attempt %s: %s", attempt, e)
            if attempt < attempts:
                time.sleep(0.2 * attempt)
        except ticket_api.ApiError as e:
            if e.status == 404:
                raise ToolError(f"{e}. Call list_tickets to see valid ids.") from e
            if e.status == 401:
                raise ToolError("The ticketing system refused this server's credentials. Tell the user to contact the administrator.") from e
            raise ToolError(str(e)) from e
    if retry:
        raise ToolError("The ticketing system is not answering. Tell the user to try again later.")
    raise ToolError("The ticketing system did not confirm the change. Read the ticket to check before you try again.")


# --- Tools that only read ---
@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def list_tickets(status: Annotated[Status | None, Field(description="Leave empty for all tickets")] = None) -> list[TicketSummary]:
    """List support tickets: id, customer, subject, status, priority and amount in rupees."""
    require("tickets:read")
    rows = call_api(ticket_api.list_tickets, status, retry=True)
    return [TicketSummary(**row) for row in rows]  # no notes here: keep the result small


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def get_ticket(ticket_id: TicketId) -> Ticket:
    """Read one ticket in full, including its notes."""
    require("tickets:read")
    return Ticket(**call_api(ticket_api.get_ticket, ticket_id, retry=True))


# --- Tools that change something ---
@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
def create_ticket(
    customer: Annotated[str, Field(min_length=2)],
    subject: Annotated[str, Field(min_length=5, description="One line that states the problem")],
    priority: Priority = "medium",
) -> Ticket:
    """Open a new ticket. Check list_tickets first so you do not create a duplicate."""
    require("tickets:write")
    return Ticket(**call_api(ticket_api.create_ticket, customer, subject, priority, retry=False))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
def update_ticket_status(
    ticket_id: TicketId,
    status: Status,
    note: Annotated[str, Field(min_length=5, description="Why the status changes")],
) -> Ticket:
    """Change the status of a ticket and record the reason."""
    require("tickets:write")
    return Ticket(**call_api(ticket_api.update_status, ticket_id, status, note, retry=False))


if __name__ == "__main__":
    if HTTP:
        mcp.run(transport="streamable-http", host="127.0.0.1", port=8000)
    else:
        mcp.run(transport="stdio")
