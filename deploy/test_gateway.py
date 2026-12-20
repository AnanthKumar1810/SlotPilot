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
