# Step 6: contract tests. They check the promises the server makes to every agent.
# No LLM and no network, so they are fast and give the same answer every time.
#   pytest -q
import asyncio

import pytest
from mcp import Client

import code4_ticket_server as server
import ticket_api


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    """Give every test its own ticket file, full permissions and a healthy API."""
    monkeypatch.setattr(ticket_api, "DB", tmp_path / "tickets.json")
    monkeypatch.setattr(ticket_api, "fail_next", 0)
    monkeypatch.setenv("TICKET_SCOPES", "tickets:read tickets:write")


def call(name, **args):
    async def go():
        async with Client(server.mcp) as client:  # in memory: no process, no port
            return await client.call_tool(name, args)
    return asyncio.run(go())


def tools():
    async def go():
        async with Client(server.mcp) as client:
            return {t.name: t for t in (await client.list_tools()).tools}
    return asyncio.run(go())


# 1. The shape: agents depend on these names and fields.
def test_tool_names_and_schemas_do_not_change():
    found = tools()
    assert set(found) == {"list_tickets", "get_ticket", "create_ticket", "update_ticket_status"}
    schema = found["update_ticket_status"].input_schema
    assert set(schema["required"]) == {"ticket_id", "status", "note"}
    assert schema["properties"]["status"]["enum"] == ["open", "waiting", "resolved"]


def test_only_read_tools_are_marked_read_only():
    read_only = {name for name, tool in tools().items() if tool.annotations.read_only_hint}
    assert read_only == {"list_tickets", "get_ticket"}


# 2. The behaviour: a write can be read back.
def test_create_then_read():
    new = call("create_ticket", customer="Test Co", subject="Printer on fire", priority="high")
    assert not new.is_error
    read = call("get_ticket", ticket_id=new.structured_content["id"])
    assert read.structured_content["subject"] == "Printer on fire"


# 3. The errors: each one tells the model what to do next.
def test_unknown_ticket_points_to_list_tickets():
    result = call("get_ticket", ticket_id="T-999")
    assert result.is_error and "list_tickets" in result.content[0].text


def test_bad_status_is_refused_before_the_api():
    assert call("update_ticket_status", ticket_id="T-101", status="closed", note="All done").is_error
    assert call("get_ticket", ticket_id="T-101").structured_content["status"] == "open"


# 4. The permissions: read access never allows a write.
def test_read_only_caller_cannot_write(monkeypatch):
    monkeypatch.setenv("TICKET_SCOPES", "tickets:read")
    result = call("create_ticket", customer="Test Co", subject="Should not exist")
    assert result.is_error and "Permission denied" in result.content[0].text
    assert len(call("list_tickets").structured_content["result"]) == 5


# 5. The failures: reads retry, writes do not.
def test_read_survives_two_failures(monkeypatch):
    monkeypatch.setattr(ticket_api, "fail_next", 2)
    assert not call("list_tickets").is_error


def test_write_is_tried_once(monkeypatch):
    monkeypatch.setattr(ticket_api, "fail_next", 1)
    result = call("create_ticket", customer="Test Co", subject="Printer on fire")
    assert result.is_error and "check before you try again" in result.content[0].text
    assert len(call("list_tickets").structured_content["result"]) == 5


# 6. The secret: the API token never reaches the model.
def test_token_never_appears_in_results(monkeypatch):
    monkeypatch.setattr(server, "API_TOKEN", "wrong-secret-token")
    result = call("list_tickets")
    assert result.is_error and "wrong-secret-token" not in result.content[0].text
