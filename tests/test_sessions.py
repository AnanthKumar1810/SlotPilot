from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from slotpilot.agent import app

CHAT = "/agent/chat"
BOOK = "Book Design review tomorrow at 3 PM for 30 minutes"


@pytest.fixture
def setup(interfaces, monkeypatch):
    rest, url, tokens, _ = interfaces
    monkeypatch.setenv("SLOTPILOT_MCP_URL", url)
    for name in ("AGENT_MODEL", "AGENT_MODEL_URL", "AGENT_MODEL_KEY"):
        monkeypatch.delenv(name, raising=False)
    return rest, [{"Authorization": "Bearer " + token} for token in tokens]


def send(c, msg, sid=None):
    r = c.post(CHAT, json={"message": msg, "session_id": sid})
    assert r.status_code == 200
    return r.json()


def test_restart_and_history(setup):
    rest, headers = setup
    with TestClient(app, headers=headers[0]) as client:
        first = send(client, BOOK)
        offer = send(client, BOOK)
    sid = offer["session_id"]
    with TestClient(app, headers=headers[0]) as client:
        selected = send(client, "second one", sid)
        assert (
            selected["result"]["starts_at"] == offer["result"]["slots"][1]["starts_at"]
        )
        assert (
            send(client, "Move it to Friday at 4 PM", sid)["result"]["id"]
            == selected["result"]["id"]
        )
        assert send(client, "cancel it", sid)["result"]["cancelled"]
        url = "/agent/sessions/" + sid
        history = client.get(url).json()
        assert history["total"] == 4
        saved = history["turns"][1]["response"]["trace"]
        assert saved == selected["trace"]
        assert [step["purpose"] for step in saved[1:]] == [
            "check_availability",
            "execute_change",
            "read_back",
        ]
        assert history["turns"][1]["response"]["trace"][-1]["tool"] == "get_appointment"
        assert client.get(url, headers=headers[1]).status_code == 404
        assert (
            client.post(
                CHAT, json={"message": "get it", "session_id": sid}, headers=headers[1]
            ).status_code
            == 404
        )
        assert rest.get("/reports/upcoming").json()[0]["id"] == first["result"]["id"]
        assert (
            rest.get("/reports/cancelled").json()[0]["id"] == selected["result"]["id"]
        )
        assert rest.get("/reports/upcoming", headers=headers[1]).json() == []


def test_stale_selection(setup):
    rest, headers = setup
    with TestClient(app, headers=headers[0]) as client:
        send(client, BOOK)
        offer = send(client, BOOK)
        chosen = offer["result"]["slots"][1]
        assert (
            rest.post(
                "/appointments", json=chosen | {"title": "New conflict"}
            ).status_code
            == 201
        )
        result = send(client, "second one", offer["session_id"])
        assert chosen not in result["result"]["slots"]
        assert len(rest.get("/appointments").json()) == 2


def test_durable_replay(setup):
    rest, headers = setup
    body = {"message": BOOK, "request_id": str(uuid4())}
    with TestClient(app, headers=headers[0]) as client:
        initial = client.post(CHAT, json=body).json()
    with TestClient(app, headers=headers[0]) as client:
        assert client.post(CHAT, json=body).json() == initial
        assert (
            client.post(CHAT, json=body | {"message": "List my meetings"}).status_code
            == 409
        )
    assert len(rest.get("/appointments").json()) == 1
