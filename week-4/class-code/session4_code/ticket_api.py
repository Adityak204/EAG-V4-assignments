# A simulated ticketing system. Think of it as "the company's API".
# It knows nothing about MCP or LLMs. It stores tickets in tickets.json.
# It checks a token, it can say no, and it can go down, like a real API.
import json
import os
from pathlib import Path

DB = Path(os.environ.get("TICKET_DB", Path(__file__).parent / "tickets.json"))
VALID_TOKEN = "demo-api-token"  # a fake token for class. A real one never goes in code.

SEED = {
    "T-101": {"customer": "Asha Traders", "subject": "Invoice INV-2001 charged twice", "status": "open", "priority": "high", "amount": 12500, "notes": []},
    "T-102": {"customer": "Blue Kite Cafe", "subject": "Cannot download invoice INV-2002", "status": "open", "priority": "low", "amount": 1800, "notes": []},
    "T-103": {"customer": "Asha Traders", "subject": "Change of billing address", "status": "resolved", "priority": "low", "amount": 0, "notes": ["Address updated."]},
    "T-104": {"customer": "Nila Books", "subject": "Refund not received for INV-1987", "status": "waiting", "priority": "high", "amount": 4300, "notes": ["Asked the bank for a reference."]},
    "T-105": {"customer": "Orbit Fitness", "subject": "Wrong GST number on INV-2010", "status": "open", "priority": "medium", "amount": 9900, "notes": []},
}


class ApiError(Exception):
    """The API answered, and the answer is no (404, 401, 422)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class ApiDown(Exception):
    """The API did not answer (timeout, 503)."""


fail_next = int(os.environ.get("TICKET_API_FAILS", "0"))  # make the next N calls fail


def _load(token: str) -> dict:
    global fail_next
    if fail_next > 0:
        fail_next -= 1
        raise ApiDown("503 Service Unavailable")
    if token != VALID_TOKEN:
        raise ApiError(401, "invalid API token")
    if not DB.exists():
        _save(SEED)
    return json.loads(DB.read_text(encoding="utf-8"))


def _save(tickets: dict) -> None:
    DB.write_text(json.dumps(tickets, indent=2, ensure_ascii=False), encoding="utf-8")


def list_tickets(token: str, status: str | None = None) -> list[dict]:
    return [{"id": i, **t} for i, t in _load(token).items() if status is None or t["status"] == status]


def get_ticket(token: str, ticket_id: str) -> dict:
    tickets = _load(token)
    if ticket_id not in tickets:
        raise ApiError(404, f"ticket {ticket_id} not found")
    return {"id": ticket_id, **tickets[ticket_id]}


def create_ticket(token: str, customer: str, subject: str, priority: str) -> dict:
    tickets = _load(token)
    ticket_id = f"T-{max((int(i[2:]) for i in tickets), default=100) + 1}"
    tickets[ticket_id] = {"customer": customer, "subject": subject, "status": "open", "priority": priority, "amount": 0, "notes": []}
    _save(tickets)
    return {"id": ticket_id, **tickets[ticket_id]}


def update_status(token: str, ticket_id: str, status: str, note: str) -> dict:
    tickets = _load(token)
    if ticket_id not in tickets:
        raise ApiError(404, f"ticket {ticket_id} not found")
    tickets[ticket_id]["status"] = status
    tickets[ticket_id]["notes"].append(note)
    _save(tickets)
    return {"id": ticket_id, **tickets[ticket_id]}
