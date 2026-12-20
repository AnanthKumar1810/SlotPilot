import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest

from slotpilot.planner import plan

MESSAGE = 'Schedule "Review 42" from 2035-05-01T10:00:00+00:00 to 2035-05-01T10:30:00+00:00. No guests.'
TOOLS = {
    name: {"description": name, "inputSchema": {}}
    for name in ("list_appointments", "book_appointment", "cancel_appointment")
}


@pytest.mark.parametrize(
    "reply",
    [
        {"tool": "book_appointment"},
        {"tool": "cancel_appointment"},
        {"tool": "book_appointment", "title": "other"},
        {"tool": "clarify"},
    ],
)
def test_binding_needs_independent_agreement(monkeypatch, reply):
    monkeypatch.setenv("AGENT_MODEL", "test")
    monkeypatch.setenv("AGENT_MODEL_URL", "http://localhost:11434/v1/chat/completions")
    monkeypatch.setenv("AGENT_EXPLICIT_ROUTING", "1")
    content = json.dumps(reply)
    calls = []

    async def post(self, url, *, json, headers):
        calls.append(json)
        assert json["messages"][-1]["content"] == MESSAGE
        enum = json["response_format"]["json_schema"]["schema"]["properties"]["tool"][
            "enum"
        ]
        assert set(enum) == set(TOOLS) | {"clarify"}
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    decision = asyncio.run(plan(MESSAGE, TOOLS, [], datetime.now(UTC)))
    assert len(calls) == 1
    if reply == {"tool": "book_appointment"}:
        assert decision["arguments"] == {
            "title": "Review 42",
            "starts_at": "2035-05-01T10:00:00+00:00",
            "ends_at": "2035-05-01T10:30:00+00:00",
            "member_ids": [],
        }
    else:
        assert "clarify" in decision


def test_classification_omits_target_but_binding_preserves_it():
    from slotpilot.explicit import bind, route_request

    uid = "f1234567-9876-4321-8123-000000000001"
    message = "cancel " + uid
    payload = route_request("test", message, TOOLS)
    assert uid not in json.dumps(payload)
    assert payload["messages"][-1]["content"] == "cancel the specified appointment"
    assert bind(message, TOOLS, datetime.now(UTC))["arguments"]["appointment_id"] == uid


def test_trailing_period():
    from slotpilot.explicit import bind

    item = bind(
        "Book Design review tomorrow at 3 PM for 30 minutes.",
        TOOLS | {"check_availability": {}},
        datetime.now(UTC),
    )
    assert item["arguments"]["title"] == "Design review"
