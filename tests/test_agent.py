import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from slotpilot import planner
from slotpilot.agent import Chat, app
from slotpilot.runtime import Run

BOOK = "Book Design review tomorrow at 3 PM for 30 minutes"
CHAT = "/agent/chat"


@pytest.fixture
def clients(interfaces, monkeypatch):
    rest, url, tokens, users = interfaces
    monkeypatch.setenv("SLOTPILOT_MCP_URL", url)
    for var in ("AGENT_MODEL", "AGENT_MODEL_URL", "AGENT_MODEL_KEY"):
        monkeypatch.delenv(var, raising=False)
    with TestClient(app, headers={"Authorization": "Bearer " + tokens[0]}) as client:
        yield client, rest, users


def ask(client, message, **kwargs):
    response = client.post(CHAT, json={"message": message, **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def test_booking_conflict_and_cancel(clients):
    client, rest, _ = clients
    first = ask(client, BOOK)
    assert first["status"] == "completed", first
    assert [s["tool"] for s in first["trace"][1:]] == [
        "check_availability",
        "book_appointment",
        "get_appointment",
    ]
    uid = first["result"]["id"]
    assert rest.get("/appointments/" + uid).json() == first["result"]
    conflict = ask(client, BOOK)
    assert len(conflict["result"]["slots"]) == 3
    assert len(ask(client, "List my meetings")["result"]["appointments"]) == 1
    assert ask(client, "Cancel " + uid)["result"]["cancelled"]
    assert ask(client, "Check availability tomorrow at 3 PM for 30 minutes")["result"][
        "available"
    ]


def test_guest_and_reschedule(clients):
    client, rest, users = clients
    uid = ask(client, BOOK)["result"]["id"]
    guest = str(users[1])
    assert ask(client, f"Add {guest} to {uid}")["result"]["member_ids"] == [guest]
    assert (
        ask(client, f"Reschedule {uid} tomorrow at 4 PM for 30 minutes")["status"]
        == "completed"
    )
    assert ask(client, f"Remove {guest} from {uid}")["result"]["member_ids"] == []
    assert (
        ask(client, "Get " + uid)["result"] == rest.get("/appointments/" + uid).json()
    )


def test_auth_before_planning(clients, monkeypatch):
    client, _, _ = clients
    model = AsyncMock()
    monkeypatch.setattr(planner, "plan", model)
    client.headers.clear()
    for headers in [{}, {"Authorization": "Bearer invalid"}]:
        assert (
            client.post(CHAT, json={"message": BOOK}, headers=headers).status_code
            == 401
        )
    model.assert_not_called()


def test_ambiguous_and_unknown(clients, monkeypatch):
    client, rest, _ = clients
    assert ask(client, "cancel that")["status"] == "clarify"
    monkeypatch.setattr(
        planner, "plan", AsyncMock(return_value={"tool": "invented", "arguments": {}})
    )
    assert ask(client, BOOK)["status"] == "failed"
    assert rest.get("/appointments").json() == []


def test_model_proposal_requires_exact_approval(clients, monkeypatch):
    client, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    proposed = {
        "tool": "book_appointment",
        "arguments": {
            "title": "Design",
            "starts_at": "2035-04-01T10:00:00Z",
            "ends_at": "2035-04-01T10:30:00Z",
        },
    }
    monkeypatch.setattr(planner, "plan", AsyncMock(return_value=proposed))
    preview = ask(client, BOOK)
    assert preview["status"] == "confirm"
    assert (
        client.post(
            CHAT,
            json={
                "message": BOOK,
                "request_id": preview["request_id"],
                "approval": {"tool": "cancel_appointment"},
            },
        ).status_code
        == 409
    )
    assert rest.get("/appointments").json() == []
    args = {"request_id": preview["request_id"], "approval": preview["proposal"]}
    booked = ask(client, BOOK, **args)
    assert booked["status"] == "completed"
    assert ask(client, BOOK, **args)["result"] == booked["result"]
    assert len(rest.get("/appointments").json()) == 1


def test_lost_reply_same_key(clients, monkeypatch):
    from mcp import ClientSession

    client, rest, _ = clients
    original = ClientSession.call_tool
    keys = []

    async def lose_first(self, name, args):
        result = await original(self, name, args)
        if name == "book_appointment":
            keys.append(args["idempotency_key"])
            if len(keys) == 1:
                raise TimeoutError
        return result

    monkeypatch.setattr(ClientSession, "call_tool", lose_first)
    assert ask(client, BOOK)["status"] == "completed"
    assert len(keys) == 2 and keys[0] == keys[1]
    assert len(rest.get("/appointments").json()) == 1


def test_stale_readback(clients, monkeypatch):
    from mcp import ClientSession

    client, _, _ = clients
    original = ClientSession.call_tool

    async def stale(self, name, args):
        result = await original(self, name, args)
        if name == "get_appointment":
            result.structuredContent["title"] = "Wrong"
        return result

    monkeypatch.setattr(ClientSession, "call_tool", stale)
    assert ask(client, BOOK)["status"] == "unverified"


def test_plan_budget(monkeypatch):
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    tool = SimpleNamespace(
        name="list_appointments",
        description="",
        inputSchema={"properties": {"offset": {"type": "integer"}}},
    )
    session = SimpleNamespace(
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=[tool])),
        call_tool=AsyncMock(
            return_value=SimpleNamespace(
                isError=False, structuredContent={"appointments": []}
            )
        ),
    )
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(
            side_effect=[
                {"tool": "list_appointments", "arguments": {"offset": i}}
                for i in range(10)
            ]
        ),
    )
    flow = Run(Chat(message="List my meetings", request_id=uuid4()))
    assert asyncio.run(flow.run(session))["status"] == "stopped"
    assert session.call_tool.call_count == 5


def test_incomplete_configuration_fails_closed(clients, monkeypatch):
    client, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "offline")
    assert client.post(CHAT, json={"message": BOOK}).status_code == 503
    assert rest.get("/appointments").json() == []


def test_ungrounded_target(clients, monkeypatch):
    client, _, _ = clients
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(
            return_value={
                "tool": "cancel_appointment",
                "arguments": {"appointment_id": str(uuid4())},
            }
        ),
    )
    assert ask(client, "cancel my meeting")["status"] == "clarify"


def test_model_cannot_claim_write_after_list(clients, monkeypatch):
    client, _, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(
            side_effect=[
                {"tool": "list_appointments", "arguments": {}},
                {"finish": True},
            ]
        ),
    )
    assert ask(client, "Cancel my review")["status"] == "clarify"
