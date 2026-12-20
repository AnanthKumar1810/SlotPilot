"""Run with the gateway test database initialized and guest.use_database=True."""

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from starlette.applications import Starlette
from starlette.testclient import TestClient

from deploy import guest, interface, memory


class SavedWorkspace(unittest.TestCase):
    def setUp(self):
        if not guest.use_database:
            self.skipTest("Initialize gateway PostgreSQL first")
        self.enterContext(
            patch.dict(os.environ, AGENT_MODEL_KEY="fake", GNANI_API_KEY="fake")
        )
        for queue in (guest.sessions, guest.starts, guest.calls, guest.hourly):
            queue.clear()
        self.client = self.enterContext(
            TestClient(
                Starlette(routes=interface.routes), base_url="https://example.test"
            )
        )
        self.open()
        self.n = 0

    def open(self):
        response = self.client.post("/review/guest", headers={"X-SlotPilot": "guest"})
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.key = data["access"]
        self.auth = {"Authorization": "Bearer " + self.key}
        self.sid = data["session_id"]
        return data

    def save(self):
        response = self.client.post(
            "/review/guest/memory",
            headers=self.auth,
            json={"action": "save", "minutes": 45, "start": 10, "end": 18},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("Secure", response.headers["set-cookie"])

    def chat(self, message):
        self.n += 1
        payload = {
            "message": message,
            "request_id": str(self.n),
            "session_id": self.sid,
        }
        response = self.client.post(
            "/review/guest/chat", headers=self.auth, json=payload
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.sid = response.json()["session_id"]
        return response.json()

    def test_reopen_and_approval_race(self):
        self.save()
        tomorrow = (datetime.now(guest.IST) + timedelta(days=1)).date().isoformat()
        with patch.object(
            guest,
            "plan",
            return_value={
                "action": "book",
                "guests": ["Rahul"],
                "date": tomorrow,
                "time": "15:00",
            },
        ):
            p = self.chat("Meet Rahul tomorrow at 3 PM")
        self.assertIn("15:45", p["proposal"]["arguments"]["ends_at"])
        guest.sessions.clear()
        restored = self.open()
        self.assertTrue(restored["memory"])
        self.assertEqual(restored["preferences"]["minutes"], 45)
        old = self.auth
        pending = self.open()["pending"]
        self.assertEqual(pending["approval"], p["proposal"])
        approved = self.client.post(
            "/review/guest/chat", headers=self.auth, json=pending
        )
        self.assertEqual(approved.status_code, 200)
        stale = self.client.post("/review/guest/chat", headers=old, json=pending)
        self.assertEqual(stale.status_code, 409)
        guest.sessions.clear()
        reopened = self.open()
        self.assertIsNone(reopened["pending"])
        self.assertEqual(len(reopened["history"]), 2)
        edit = self.chat("Change that to one hour")
        self.assertEqual(
            edit["proposal"]["arguments"]["id"], approved.json()["result"]["id"]
        )
        context = memory.context(guest.sessions[self.key], "Rahul")
        self.assertTrue(context["related"])
        self.assertEqual(context["frequent_lengths"], [(45, 1)])

    def test_restore_guest_and_duration_edits(self):
        self.save()
        tomorrow = (datetime.now(guest.IST) + timedelta(days=1)).date().isoformat()
        with patch.object(
            guest,
            "plan",
            return_value={
                "action": "book",
                "guests": ["Rahul"],
                "date": tomorrow,
                "time": "15:00",
                "minutes": 40,
            },
        ):
            self.chat("Meet Rahul tomorrow at three")

        def approve_after_restart():
            guest.sessions.clear()
            pending = self.open()["pending"]
            response = self.client.post(
                "/review/guest/chat", headers=self.auth, json=pending
            )
            self.assertEqual(response.status_code, 200)
            return response.json()["result"]

        original = approve_after_restart()
        self.chat("Change that to one hour")
        moved = approve_after_restart()
        guest.sessions.clear()
        self.open()
        self.chat("Also include the pria.")
        updated = approve_after_restart()
        self.assertEqual(updated["id"], original["id"])
        self.assertEqual(updated["starts_at"], original["starts_at"])
        self.assertEqual(updated["ends_at"], moved["ends_at"])
        self.assertEqual(updated["member_ids"], ["Rahul", "Priya"])
        self.assertEqual(
            [e for e in self.open()["events"] if e["id"] == original["id"]], [updated]
        )

    def test_previous_day_clear_and_isolation(self):
        self.save()
        self.open()
        original = self.auth
        self.client.cookies.clear()
        self.assertEqual(
            self.client.get("/review/guest/calendar", headers=original).status_code, 401
        )
        self.assertFalse(self.open()["memory"])
        self.save()
        self.open()
        proposal = self.chat(
            "Move yesterday’s meeting with Rahul to Friday and include Priya."
        )
        args = proposal["proposal"]["arguments"]
        self.assertEqual(args["member_ids"], ["Rahul", "Priya"])
        self.assertEqual(datetime.fromisoformat(args["starts_at"]).weekday(), 4)
        cookie = self.client.cookies.get(memory.COOKIE)
        cleared = self.client.post(
            "/review/guest/memory", headers=self.auth, json={"action": "clear"}
        )
        self.assertEqual(cleared.status_code, 200)
        self.client.cookies.set(memory.COOKIE, cookie)
        self.assertFalse(self.open()["memory"])
