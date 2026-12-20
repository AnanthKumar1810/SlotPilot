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
