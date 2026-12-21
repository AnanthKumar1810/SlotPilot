"""Standalone launcher checks. Run python -m unittest deploy.test_gateway."""

import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from deploy import entrypoint as gateway


class LaunchTests(unittest.TestCase):
    def bootstrap(self, keys, users):
        with (
            patch.dict(os.environ, DATABASE_URL="unused", API_TOKEN="unused"),
            patch.object(gateway.psycopg, "connect") as connect,
            patch.object(gateway.command, "upgrade"),
            patch.object(gateway, "provision") as provision,
        ):
            db = connect.return_value.__enter__.return_value
            db.execute.return_value.fetchone.side_effect = [keys, users]
            gateway.bootstrap()
            return provision, db

    def test_fresh_directory_is_seeded(self):
        provision, db = self.bootstrap(None, None)
        provision.assert_called_once_with(
            db, "00000000-0000-0000-0000-000000000001", "unused"
        )

    def test_existing_key_survives(self):
        provision, _ = self.bootstrap((1,), (1,))
        provision.assert_not_called()

    def test_revoking_last_key_blocks_bootstrap(self):
        with self.assertRaisesRegex(RuntimeError, "no active keys"):
            self.bootstrap(None, (1,))

    def test_dead_child_requests_shutdown_even_on_clean_exit(self):
        children = [Mock() for _ in gateway.SERVICES]
        for child in children:
            child.poll.return_value = None
        children[1].poll.side_effect = [None, 0]
        server = SimpleNamespace(should_exit=False)
        state = SimpleNamespace(server=server, children=children)
        with patch.object(gateway.asyncio, "sleep") as delay:
            asyncio.run(gateway.supervise(SimpleNamespace(state=state)))
            delay.assert_awaited_once()
        self.assertTrue(server.should_exit)
        self.assertIn("8001", state.failure)

    def test_failed_child_causes_nonzero_exit(self):
        with (
            patch.dict(os.environ, PORT="10000"),
            patch.object(gateway, "bootstrap"),
            patch.object(gateway.uvicorn, "Server") as server,
        ):

            def fail():
                app = server.call_args.args[0].app
                app.state.failure = "Service unavailable"

            server.return_value.run.side_effect = fail
            with self.assertRaisesRegex(SystemExit, "Service unavailable"):
                gateway.main()


def test_existing_bootstrap_without_token():
    with (
        patch.dict(os.environ, {"DATABASE_URL": "unused"}, clear=True),
        patch.object(gateway.psycopg, "connect") as connect,
        patch.object(gateway.command, "upgrade"),
        patch.object(gateway, "provision") as provision,
    ):
        connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (
            1,
        )
        gateway.bootstrap()
        provision.assert_not_called()


def test_reject_untrusted_mcp_origin():
    from starlette.requests import Request

    scope = {
        "type": "http",
        "app": SimpleNamespace(state=SimpleNamespace(children=[])),
        "path": "/mcp",
        "headers": [(b"host", b"localhost"), (b"origin", b"https://elsewhere.invalid")],
    }
    assert asyncio.run(gateway.proxy(Request(scope))).status_code == 403


def test_mcp_host_allowlist_is_explicit():
    from slotpilot.mcp_server import SchedulingServer

    with patch.dict(
        os.environ, SLOTPILOT_ALLOWED_HOSTS="demo.example.org, test.example.org:8001"
    ):
        assert (
            "test.example.org:8001"
            in SchedulingServer().settings.transport_security.allowed_hosts
        )
    with (
        patch.dict(os.environ, SLOTPILOT_ALLOWED_HOSTS="*"),
        unittest.TestCase().assertRaises(ValueError),
    ):
        SchedulingServer()


def test_render_demo_bootstrap_keys():
    from base64 import b64encode

    first = b64encode(b"\xfb" * 32).decode()
    second = b64encode(b"\xff" * 32).decode()
    with (
        patch.dict(
            os.environ,
            {"DATABASE_URL": "unused", "API_TOKEN": first, "DEMO_PRIYA_TOKEN": second},
            clear=True,
        ),
        patch.object(gateway.psycopg, "connect") as connect,
        patch.object(gateway.command, "upgrade"),
    ):
        db = connect.return_value.__enter__.return_value
        db.execute.return_value.fetchone.side_effect = [None, None]
        gateway.bootstrap()
        keys = [
            c for c in db.execute.call_args_list if "INSERT INTO api_keys" in c.args[0]
        ]
        assert [k.args[1][0][-1] for k in keys] == ["1", "3"]
        assert keys[0].args[1][1] != keys[1].args[1][1]
        assert "DEMO_PRIYA_TOKEN" not in os.environ
        assert "API_TOKEN" not in os.environ


def test_voice_review_before_sending(tmp_path, monkeypatch):
    import sys
    import wave

    import httpx

    from deploy import voice

    clip = tmp_path / "demo.wav"
    with wave.open(str(clip), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(3200))
    monkeypatch.setattr(sys, "argv", ["voice", str(clip)])
    monkeypatch.setenv("GNANI_API_KEY", "speech-only")
    monkeypatch.setenv("API_TOKEN", "calendar-only")
    monkeypatch.setenv("BASE_URL", "https://calendar.example.org")
    calls = []

    def request(client, url, **kwargs):
        calls.append(str(url))
        if str(url) == "https://api.vachana.ai/stt/v3":
            assert kwargs["headers"] == {"X-API-Key-ID": "speech-only"}
            assert kwargs["data"]["format"] == "transliterate"
            assert kwargs["data"]["model"] == "prisma-v3.0"
            assert kwargs["data"]["language_code"] == "indic-auto"
            assert kwargs["data"]["multi_lang_codes"] == "te-IN,en-IN"
            reply = {"transcript": "Rahul tho repu afternoon meeting schedule cheyyi."}
        else:
            assert str(url) == "https://calendar.example.org/agent/chat"
            assert kwargs["headers"] == {"Authorization": "Bearer calendar-only"}
            assert set(kwargs["json"]) == {"message"}
            reply = {
                "message": "How long?",
                "status": "clarify",
                "session_id": "synthetic",
            }
        return httpx.Response(200, json=reply, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", request)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    voice.main()
    assert len(calls) == 1
    monkeypatch.setattr("builtins.input", lambda _: "SEND")
    voice.main()
    assert len(calls) == 3


def test_web_assets_and_voice_access(monkeypatch):
    from unittest.mock import AsyncMock

    from starlette.applications import Starlette
    from starlette.testclient import TestClient

    from deploy import interface

    app = Starlette(routes=interface.routes)
    app.state.client = AsyncMock()
    client = TestClient(app)
    response = client.get("/")
    assert "Scheduling assistant" in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    for path in ("app.js", "demo.js", "voice.js", "flight.svg", "mark.svg", "app.css"):
        assert client.get("/assets/" + path).status_code == 200
    assert client.post("/review/voice").status_code == 401
    app.state.client.get.return_value.status_code = 401
    headers = {"Authorization": "Bearer example", "Content-Type": "audio/wav"}
    assert client.post("/review/voice", headers=headers).status_code == 401
    app.state.client.get.return_value.status_code = 200
    monkeypatch.delenv("GNANI_API_KEY", raising=False)
    assert client.post("/review/voice", headers=headers).status_code == 503
    monkeypatch.setenv("GNANI_API_KEY", "private")
    monkeypatch.setattr(interface, "speech", lambda data, key: "Test transcript")
    assert client.post("/review/voice", headers=headers, content=b"demo").json() == {
        "text": "Test transcript"
    }
    assert (
        client.post(
            "/review/voice", headers=headers, content=b"a" * 4000001
        ).status_code
        == 413
    )


def test_timbre_access_and_reply_limits(monkeypatch):
    from unittest.mock import AsyncMock

    from starlette.applications import Starlette
    from starlette.testclient import TestClient

    from deploy import interface

    app = Starlette(routes=interface.routes)
    app.state.client = AsyncMock()
    client = TestClient(app)
    path = "/review/speak"
    headers = {"Authorization": "Bearer demo", "Content-Type": "text/plain"}
    mock = AsyncMock(return_value=b"audio")
    monkeypatch.setattr(interface, "synthesize", mock)
    monkeypatch.setenv("GNANI_API_KEY", "provider")
    assert client.post(path).status_code == 401
    app.state.client.get.return_value.status_code = 401
    assert client.post(path, headers=headers, content="hello").status_code == 401
    app.state.client.get.return_value.status_code = 200
    for text in ["", "a" * 451, "a\nb", "a\u200cb", "a\u202eb"]:
        assert client.post(path, headers=headers, content=text).status_code == 400
    assert client.post(path, headers=headers, content="a" * 1801).status_code == 413
    mock.assert_not_called()
    response = client.post(path, headers=headers, content="Hello")
    mock.assert_awaited_once_with("Hello", "provider")
    assert response.content == b"audio"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "audio/wav"

    reply = interface.guest.telugu_reply(
        {
            "result": {"id": "example", "title": "Meeting with Rahul"},
            "message": "Booked",
        }
    )
    assert client.post(path, headers=headers, content=reply).status_code == 200
    mock.assert_awaited_with("Meeting with Rahul వివరాలు క్యాలెండర్లో సేవ్ చేశాను.", "provider")
