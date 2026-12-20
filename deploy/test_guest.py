"""Test guest boundaries without using any external provider."""

import os
import unittest
from unittest.mock import AsyncMock, patch

from starlette.applications import Starlette
from starlette.testclient import TestClient

from deploy import guest, interface


class GuestTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(os.environ, AGENT_MODEL_KEY="fake", GNANI_API_KEY="fake")
        )
        for collection in (guest.sessions, guest.starts, guest.calls, guest.hourly):
            collection.clear()
        self.client = self.enterContext(TestClient(Starlette(routes=interface.routes)))
        self.planner = self.enterContext(
            patch.object(guest, "plan", new_callable=AsyncMock)
        )
        self.a = self.create()
        self.b = self.create()

    def create(self):
        r = self.client.post("/review/guest", headers={"X-SlotPilot": "guest"})
        self.assertEqual(r.status_code, 201)
        return {"Authorization": "Bearer " + r.json()["access"]}

    def rows(self, h):
        return self.client.get("/review/guest/calendar", headers=h).json()

    def turn(self, body, h=None):
        return self.client.post("/review/guest/chat", headers=h or self.a, json=body)

    def test_isolation_approval_and_replay(self):
        baseline = self.rows(self.b)
        self.assertNotEqual(self.rows(self.a)[0]["id"], baseline[0]["id"])
        self.planner.return_value = {
            "action": "book",
            "title": "Alpha",
            "date": "2033-01-01",
            "time": "15:00",
            "minutes": 30,
        }
        body = {"message": "book Alpha", "request_id": "one"}
        r = self.turn(body).json()
        approve = dict(body, session_id=r["session_id"], approval=r["proposal"])
        self.assertEqual(self.turn(approve, self.b).status_code, 409)
        self.assertEqual(self.turn(dict(approve, approval={})).status_code, 409)
        self.assertEqual(len(self.rows(self.a)), len(baseline))
        self.assertEqual(self.turn(approve).json()["status"], "completed")
        self.assertEqual(self.turn(approve).status_code, 409)
        self.assertEqual(len(self.rows(self.a)), len(baseline) + 1)
        self.assertEqual(self.rows(self.b), baseline)
        self.planner.assert_awaited_once()

    def test_conversation_and_conflict(self):
        self.planner.side_effect = [
            {"action": "book", "guests": ["Rahul"]},
            {"action": "book", "date": "2033-03-01", "time": "10:00", "minutes": 30},
        ]
        first = self.turn({"message": "meet Rahul", "request_id": "1"}).json()
        self.assertEqual(first["status"], "clarify")
        second = {
            "message": "at ten for thirty",
            "request_id": "2",
            "session_id": first["session_id"],
        }
        r = self.turn(second).json()
        self.assertEqual(r["proposal"]["arguments"]["member_ids"], ["Rahul"])
        self.turn(dict(second, approval=r["proposal"]))
        self.planner.side_effect = None
        self.planner.return_value = {
            "action": "book",
            "date": "2033-03-01",
            "time": "10:00",
            "minutes": 30,
        }
        self.assertEqual(
            self.turn({"message": "book", "request_id": "3"}).json()["status"],
            "conflict",
        )

    def test_limits_expiration_and_denied_access(self):
        self.assertEqual(self.client.post("/review/guest").status_code, 403)
        self.assertEqual(self.client.get("/review/guest/calendar").status_code, 401)
        g = guest.sessions[self.a["Authorization"].split()[1]]
        g.remaining["chat"] = 0
        self.assertEqual(self.turn({}).status_code, 429)
        g.remaining["voice"] = g.remaining["speak"] = 0
        for path in ("voice", "speak"):
            self.assertEqual(
                self.client.post("/review/" + path, headers=self.a).status_code, 429
            )
        g.expiry = 0
        expired = self.turn({})
        self.assertEqual(expired.status_code, 401)
        self.assertEqual(expired.json()["code"], "guest_expired")
        self.assertTrue(self.rows(self.b))
        self.planner.assert_not_awaited()

    def test_shared_limit(self):
        for _ in range(60):
            self.assertEqual(self.turn({}).status_code, 422 if _ < 30 else 429)
        for _ in range(30):
            self.assertEqual(self.turn({}, self.b).status_code, 422)
        self.assertEqual(self.turn({}, self.create()).status_code, 429)

    def test_retry_only_interpretation(self):
        self.planner.side_effect = [ValueError(), {"action": "list"}]
        result = self.turn({"message": "list", "request_id": "recover"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.planner.await_count, 2)
        self.assertEqual(result.json()["remaining"]["chat"], 29)
        self.assertEqual(len(guest.calls), 2)
