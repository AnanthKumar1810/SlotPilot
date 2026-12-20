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
        annotations=SimpleNamespace(readOnlyHint=True, openWorldHint=False),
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
    flow = Run(Chat(message="Find design meetings", request_id=uuid4()))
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


def test_changed_target_blocks_confirmed_cancel(clients, monkeypatch):
    client, rest, _ = clients
    booked = ask(client, BOOK)
    uid = booked["result"]["id"]
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    plan = AsyncMock(
        return_value={
            "tool": "cancel_appointment",
            "arguments": {"appointment_id": uid},
        }
    )
    monkeypatch.setattr(planner, "plan", plan)
    sid = booked["session_id"]
    preview = ask(client, "Cancel it", session_id=sid)
    assert preview["target"]["id"] == uid
    path = "/appointments/" + uid
    assert (
        rest.patch(
            path,
            json={
                "starts_at": "2036-05-01T09:00:00Z",
                "ends_at": "2036-05-01T10:00:00Z",
            },
        ).status_code
        == 200
    )
    reply = ask(
        client,
        "Cancel it",
        session_id=sid,
        request_id=preview["request_id"],
        approval=preview["proposal"],
    )
    assert reply["status"] == "conflict"
    assert not rest.get(path).json()["cancelled"]
    assert plan.await_count == 1


def test_changed_slot_rejected_after_preview(clients, monkeypatch):
    client, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    args = {
        "title": "Review",
        "starts_at": "2035-04-01T10:00:00Z",
        "ends_at": "2035-04-01T10:30:00Z",
    }
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(return_value={"tool": "book_appointment", "arguments": args}),
    )
    preview = ask(client, BOOK)
    assert rest.post("/appointments", json=args).status_code == 201
    reply = ask(
        client, BOOK, request_id=preview["request_id"], approval=preview["proposal"]
    )
    assert reply["status"] == "conflict"
    assert len(rest.get("/appointments").json()) == 1


def test_annotations_cannot_elevate_permissions():
    from slotpilot.runtime import approved_tool

    read = SimpleNamespace(
        readOnlyHint=True, openWorldHint=False, destructiveHint=False
    )
    for name in ("untrusted", "cancel_appointment", "book_appointment"):
        assert not approved_tool(SimpleNamespace(name=name, annotations=read))
    assert not approved_tool(SimpleNamespace(name="get_appointment", annotations=None))


def test_locked_version_guard(conn, users):
    from datetime import UTC, datetime, timedelta

    from slotpilot import access, scheduling

    owner = users[0]
    t = datetime(2035, 1, 1, tzinfo=UTC)
    row = scheduling.book(conn, owner, "Design", t, t + timedelta(hours=1), [])
    uid = row["id"]
    scheduling.reschedule(
        conn, owner, uid, t + timedelta(hours=2), t + timedelta(hours=3)
    )
    with pytest.raises(scheduling.Conflict):
        access.mutate(
            conn,
            owner,
            "stale",
            scheduling.cancel,
            appointment_id=uid,
            expected_version=access.version(row),
        )
    current = scheduling.get(conn, owner, uid)
    assert not current["cancelled"]
    assert access.mutate(
        conn,
        owner,
        "fresh",
        scheduling.cancel,
        appointment_id=uid,
        expected_version=access.version(current),
    )["cancelled"]


def test_draft_change_conflict_new_slot_and_yes(clients, monkeypatch):
    c, rest, users = clients
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    guest = str(users[1])
    start = "2035-05-01T15:00:00Z"
    half = "2035-05-01T15:30:00Z"
    end = "2035-05-01T16:00:00Z"
    assert (
        rest.post(
            "/appointments", json={"title": "Busy", "starts_at": half, "ends_at": end}
        ).status_code
        == 201
    )

    def proposal(title, s, e):
        return {
            "tool": "book_appointment",
            "arguments": {
                "title": title,
                "starts_at": s,
                "ends_at": e,
                "member_ids": [guest],
            },
        }

    plan = AsyncMock(
        side_effect=[
            proposal("Review", start, half),
            proposal("Review", start, end),
            proposal("Project Discussion", end, "2035-05-01T17:00:00Z"),
            {"tool": "list_appointments", "arguments": {}},
        ]
    )
    monkeypatch.setattr(planner, "plan", plan)
    original = ask(c, "Book Review with " + guest)
    assert original["status"] == "confirm"
    sid = original["session_id"]
    conflict = ask(c, "Actually, make it an hour", session_id=sid)
    context = plan.await_args.kwargs["context"]
    assert context["draft"]["proposal"] == original["proposal"]
    assert context["recent"][-1]["status"] == "confirm"
    assert conflict["status"] == "conflict" and conflict["result"]["slots"]
    updated = ask(c, "Use the first one. Call it Project Discussion", session_id=sid)
    assert updated["status"] == "confirm" and plan.await_args.kwargs["context"][
        "pending"
    ]["member_ids"] == [guest]
    assert len(rest.get("/appointments").json()) == 1
    done = ask(c, "Yes", session_id=sid)
    assert (
        done["planner"] == "approval"
        and done["result"]["title"] == "Project Discussion"
    )
    assert done["result"]["member_ids"] == [guest] and plan.await_count == 3
    ask(c, "List my meetings", session_id=sid)
    history = c.get("/agent/sessions/" + sid).json()
    assert history["state"]["active"]["id"] == done["result"]["id"]
    assert ask(c, "Yes", session_id=sid)["status"] == "clarify"
    assert len(rest.get("/appointments").json()) == 2


def test_stale_yes_and_wrong_verb(clients, monkeypatch):
    c, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    args = {
        "title": "Review",
        "starts_at": "2035-06-01T15:00:00Z",
        "ends_at": "2035-06-01T16:00:00Z",
    }
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(return_value={"tool": "book_appointment", "arguments": args}),
    )
    sid = ask(c, BOOK)["session_id"]
    assert ask(c, "cancel it", session_id=sid)["status"] == "clarify"
    assert ask(c, "yes", session_id=sid)["status"] == "clarify"
    sid = ask(c, BOOK)["session_id"]
    assert rest.post("/appointments", json=args).status_code == 201
    assert ask(c, "avunu", session_id=sid)["status"] == "conflict"
    assert len(rest.get("/appointments").json()) == 1


def test_deterministic_label(clients, monkeypatch):
    c, _, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    assert (
        ask(c, "Find a 45-minute slot with Alex tomorrow afternoon")["planner"]
        == "deterministic"
    )


def test_yes_rechecks_target(clients, monkeypatch):
    c, rest, _ = clients
    event = ask(c, BOOK)
    uid = event["result"]["id"]
    sid = event["session_id"]
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(
            return_value={
                "tool": "cancel_appointment",
                "arguments": {"appointment_id": uid},
            }
        ),
    )
    assert ask(c, "Cancel it", session_id=sid)["status"] == "confirm"
    path = "/appointments/" + uid
    assert (
        rest.patch(
            path,
            json={
                "starts_at": "2035-06-01T12:00:00Z",
                "ends_at": "2035-06-01T13:00:00Z",
            },
        ).status_code
        == 200
    )
    assert ask(c, "Yes", session_id=sid)["status"] == "conflict"
    assert not rest.get(path).json()["cancelled"]


def test_expired_yes_cannot_execute(clients, monkeypatch, dsn):
    import psycopg

    c, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    args = {
        "title": "Review",
        "starts_at": "2035-06-01T15:00:00Z",
        "ends_at": "2035-06-01T16:00:00Z",
    }
    model = AsyncMock(return_value={"tool": "book_appointment", "arguments": args})
    monkeypatch.setattr(planner, "plan", model)
    preview = ask(c, BOOK)
    assert preview["status"] == "confirm"
    with psycopg.connect(dsn) as db:
        db.execute(
            "UPDATE chat_turns SET started_at=started_at-interval '11 minutes' WHERE request_id=%s",
            (preview["request_id"],),
        )
    assert ask(c, "Yes", session_id=preview["session_id"])["status"] == "clarify"
    assert model.await_count == 1
    assert rest.get("/appointments").json() == []


@pytest.mark.parametrize(
    "prompt",
    [
        "Show Design review",
        "Move Design review to Friday at 4 PM",
        "Don't cancel {uid}",
        "List my meetings",
    ],
)
def test_model_cannot_substitute_cancellation(clients, monkeypatch, prompt):
    c, rest, _ = clients
    uid = ask(c, BOOK)["result"]["id"]
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(
            side_effect=[
                {"tool": "list_appointments", "arguments": {}},
                {"tool": "cancel_appointment", "arguments": {"appointment_id": uid}},
            ]
        ),
    )
    reply = ask(c, prompt.format(uid=uid))
    assert reply["status"] in {"completed", "clarify"}
    assert "proposal" not in reply
    assert ask(c, "yes", session_id=reply["session_id"])["status"] == "clarify"
    assert not rest.get("/appointments/" + uid).json()["cancelled"]


def test_title_edit_uses_verified_calendar_and_preserves_duration(clients, monkeypatch):
    c, rest, _ = clients
    item = ask(c, BOOK)["result"]
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    reply = ask(c, "Could you move Design review to tomorrow at 6 pm?")
    assert reply["status"] == "confirm" and reply["planner"] == "deterministic"
    assert reply["proposal"]["arguments"]["appointment_id"] == item["id"]
    assert "18:30" in reply["message"] and "Reschedule" in reply["message"]
    assert rest.get("/appointments").json() == [item]
    moved = ask(c, "Yes", session_id=reply["session_id"])
    assert moved["status"] == "completed"
    assert moved["result"]["starts_at"] != item["starts_at"]
    second = ask(c, "Can you cancel Design review?")
    assert second["proposal"]["arguments"]["appointment_id"] == item["id"]
    assert "Cancel" in second["message"]
    assert ask(c, "avunu", session_id=second["session_id"])["result"]["cancelled"]


@pytest.mark.parametrize(
    "prompt",
    [
        "Arrange a call with Priya and Rahul",
        "Schedule an appointment",
        "Shift it to the third slot",
    ],
)
def test_incomplete_first_turn_needs_details(clients, monkeypatch, prompt):
    c, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    reply = ask(c, prompt)
    assert reply["status"] == "clarify" and reply["planner"] == "deterministic"
    assert "proposal" not in reply and "result" not in reply
    assert rest.get("/appointments").json() == []


def test_duplicate_title_never_generates_approval(clients, monkeypatch):
    c, rest, _ = clients
    for time in ("3 PM", "5 PM"):
        assert ask(c, BOOK.replace("3 PM", time))["status"] == "completed"
    before = rest.get("/appointments").json()
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    reply = ask(c, "Cancel Design review")
    assert reply["status"] == "clarify" and "proposal" not in reply
    assert ask(c, "Yes", session_id=reply["session_id"])["status"] == "clarify"
    assert rest.get("/appointments").json() == before


@pytest.mark.parametrize("intent", ["book_appointment", "clarify"])
def test_window_duration_guest_and_approval(clients, monkeypatch, intent):
    import json

    import httpx

    from slotpilot import reviewer

    c, rest, users = clients
    directory = {"rahul": str(users[1]), "priya": str(users[2])}
    monkeypatch.setattr(reviewer, "DEMO", directory)
    monkeypatch.setenv("SLOTPILOT_DEMO_NAMES", "1")
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    original_post = httpx.AsyncClient.post

    async def classify(self, url, **kwargs):
        if str(url).startswith("https://model.invalid"):
            assert "tools" not in kwargs["json"]
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={
                    "choices": [{"message": {"content": json.dumps({"tool": intent})}}]
                },
            )
        return await original_post(self, url, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", classify)
    first = ask(c, "Priya tho repu morning call book cheyi.")
    assert first["status"] == "clarify" and "long" in first["message"]
    assert len(first["trace"]) == 1
    sid = first["session_id"]
    offer = ask(c, "45 minutes. Rahul ni add cheyyi.", session_id=sid)
    assert offer["status"] == "completed"
    assert offer["search_window"]["duration_minutes"] == 45
    preview = ask(c, "First one.", session_id=sid)
    assert preview["status"] == "confirm"
    assert set(preview["proposal"]["arguments"]["member_ids"]) == set(
        directory.values()
    )
    assert rest.get("/appointments").json() == []
    done = ask(c, "Avunu", session_id=sid)
    assert done["status"] == "completed"
    assert rest.get("/appointments").json() == [done["result"]]


def test_missing_or_unrecognized_window_details_do_not_trigger_search():
    from datetime import UTC, datetime

    from slotpilot import window

    now = datetime(2030, 5, 2, tzinfo=UTC)
    prompt = "Schedule a meeting with Alex tomorrow afternoon"
    assert "clarify" in window.incomplete(prompt, now, {})
    waiting = window.incomplete(prompt, now, {"alex": str(uuid4())})
    context = {"awaiting_duration": waiting}
    for message in ["0 minutes", "25 hours", "30 minutes and add Unknown", "yes"]:
        assert "clarify" in window.followup(message, context, {}, now)
    assert window.followup("30 minutes", {}, {}, now) is None


def test_reviewer_rejection_invalidates_both_approval_paths(clients, monkeypatch):
    client, rest, _ = clients
    monkeypatch.setenv("AGENT_MODEL", "stub")
    monkeypatch.setenv("AGENT_MODEL_URL", "https://model.invalid")
    monkeypatch.setattr(
        planner,
        "plan",
        AsyncMock(
            return_value={
                "tool": "book_appointment",
                "arguments": {
                    "title": "Design review",
                    "starts_at": "2035-06-01T15:00:00Z",
                    "ends_at": "2035-06-01T16:00:00Z",
                },
            }
        ),
    )
    preview = ask(client, BOOK)
    sid = preview["session_id"]
    assert preview["status"] == "confirm"
    assert "discarded" in ask(client, "Reject proposal", session_id=sid)["message"]
    assert ask(client, "Yes", session_id=sid)["status"] == "clarify"
    assert (
        client.post(
            CHAT,
            json={
                "message": BOOK,
                "session_id": sid,
                "request_id": preview["request_id"],
                "approval": preview["proposal"],
            },
        ).status_code
        == 409
    )
    assert rest.get("/appointments").json() == []
