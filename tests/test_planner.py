import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest

from slotpilot.planner import plan

TOOLS = {
    "get_appointment": {
        "description": "Read",
        "inputSchema": {
            "type": "object",
            "properties": {"appointment_id": {"type": "string"}},
        },
    }
}
NOW = datetime(2035, 1, 1, tzinfo=UTC)


def provider(monkeypatch, reply):
    monkeypatch.setenv("AGENT_MODEL", "local")
    monkeypatch.setenv("AGENT_MODEL_URL", "http://localhost:11434/v1/chat/completions")
    monkeypatch.setenv("AGENT_MODEL_KEY", "test-key")

    async def post(self, url, *, json, headers):
        assert headers["Authorization"] == "Bearer test-key"
        assert "test-key" not in str(json)
        assert "session-secret" not in str(json)
        assert json["tools"][0]["function"]["name"] == "get_appointment"
        if reply is None:
            raise httpx.ReadTimeout("session-secret")
        return httpx.Response(
            200,
            json={"choices": [{"message": reply}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)


def run():
    return asyncio.run(
        plan(
            "Read my review",
            TOOLS,
            [
                {
                    "tool": "list_appointments",
                    "arguments": {},
                    "result": {
                        "token": "session-secret",
                        "appointments": [{"id": "abc"}],
                    },
                }
            ],
            NOW,
        )
    )


def call(name="get_appointment", **arguments):
    return {
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def test_discovered_tool(monkeypatch):
    provider(monkeypatch, {"tool_calls": [call(appointment_id="abc")]})
    assert run() == {"tool": "get_appointment", "arguments": {"appointment_id": "abc"}}


def test_never_trust_success_text(monkeypatch):
    provider(monkeypatch, {"content": "Booking complete!"})
    result = asyncio.run(plan("Design", TOOLS, [], NOW))
    assert run() == {"finish": True}
    assert result["clarify"].endswith("?")
    assert "complete" not in result["clarify"]


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {"tool_calls": [call("fake")]},
        {"tool_calls": [call(actor="x")]},
        {"tool_calls": [call(), call()]},
    ],
)
def test_invalid_or_unavailable(monkeypatch, reply):
    provider(monkeypatch, reply)
    with pytest.raises(ValueError, match="Model unavailable") as error:
        run()
    assert "session-secret" not in str(error.value)


def test_context_is_bounded_and_filtered(monkeypatch):
    from slotpilot.planner import context_for

    monkeypatch.setenv("SLOTPILOT_DEMO_NAMES", "1")
    monkeypatch.setenv("AGENT_MODEL_KEY", "privatevalue")
    turns = [
        {
            "message": f"{i} Bearer privatevalue",
            "response": {
                "status": "completed",
                "result": {"token": "hidden", "id": "marker"},
            },
        }
        for i in range(9)
    ]
    ctx = context_for({"active": {"id": "x", "secret": "hidden"}}, turns)
    assert len(ctx["recent"]) == 6 and ctx["recent"][0]["message"].startswith("3 ")
    assert "privatevalue" not in str(ctx) and "hidden" not in str(ctx)
    assert ctx["directory"]["rahul"].endswith("2")
