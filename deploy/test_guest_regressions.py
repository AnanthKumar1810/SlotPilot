"""Regression tests for defects found in live QA of the guest calendar (Dec 2026).

Gemini is mocked: each test fixes what the model returned and checks that the
server-side decision is safe. Run: python -m pytest -q deploy/test_guest_regressions.py
"""

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
from starlette.applications import Starlette
from starlette.testclient import TestClient

from deploy import guest, interface

IST = guest.IST


def day(offset):
    return (datetime.now(IST) + timedelta(days=offset)).date().isoformat()


class Regressions(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(os.environ, AGENT_MODEL_KEY="fake", GNANI_API_KEY="fake")
        )
        for c in (guest.sessions, guest.starts, guest.calls, guest.hourly):
            c.clear()
        self.client = self.enterContext(TestClient(Starlette(routes=interface.routes)))
        self.planner = self.enterContext(
            patch.object(guest, "plan", new_callable=AsyncMock)
        )
        r = self.client.post("/review/guest", headers={"X-SlotPilot": "guest"})
        self.h = {"Authorization": "Bearer " + r.json()["access"]}
        self.sid = None
        self.n = 0

    def say(self, message, decision=None):
        if decision is not None:
            self.planner.return_value = decision
        self.n += 1
        body = {"message": message, "request_id": f"r{self.n}"}
        if self.sid:
            body["session_id"] = self.sid
        r = self.client.post("/review/guest/chat", headers=self.h, json=body)
        data = r.json()
        self.sid = data.get("session_id", self.sid)
        self.last = (body, data)
        return data

    def approve(self):
        body, data = self.last
        approval = dict(body, session_id=data["session_id"], approval=data["proposal"])
        return self.client.post(
            "/review/guest/chat", headers=self.h, json=approval
        ).json()

    def rows(self):
        return self.client.get("/review/guest/calendar", headers=self.h).json()

    def book(self, title, date, time, minutes=30):
        r = self.say(
            "Book " + title,
            {
                "action": "book",
                "title": title,
                "date": date,
                "time": time,
                "minutes": minutes,
            },
        )
        self.assertEqual(r["status"], "confirm", r)
        self.assertEqual(self.approve()["status"], "completed")

    # QA-01 (P0): cancel/move without a resolvable target silently used the last booking
    def test_cancel_by_time_targets_meeting_at_that_time(self):
        self.book("Alpha", day(1), "15:00")
        r = self.say(
            "Cancel my 2 PM meeting tomorrow",
            {"action": "cancel", "date": day(1), "time": "14:00"},
        )
        self.assertEqual(r["status"], "confirm", r)
        self.assertEqual(r["proposal"]["arguments"]["title"], "Client call")

    def test_cancel_without_any_reference_asks(self):
        self.book("Alpha", day(1), "15:00")
        r = self.say("Cancel my meeting", {"action": "cancel"})
        self.assertEqual(r["status"], "clarify", r)
        self.assertNotIn("proposal", r)

    # QA-02 (P1): list ignored the requested date
    def test_list_is_filtered_by_date(self):
        r = self.say(
            "What meetings do I have tomorrow?", {"action": "list", "date": day(1)}
        )
        titles = [e["title"] for e in r["result"]["appointments"]]
        self.assertEqual(titles, ["Focus time", "Client call", "Weekly review"])
        self.assertIn("3", r["message"])

    # QA-03 (P0): bookings in the past were proposed
    def test_past_start_is_rejected(self):
        r = self.say(
            "Book a call yesterday at 8 AM",
            {
                "action": "book",
                "title": "Call",
                "date": day(-1),
                "time": "08:00",
                "minutes": 30,
            },
        )
        self.assertEqual(r["status"], "clarify", r)
        self.assertNotIn("proposal", r)

    def test_suggestions_never_start_in_the_past(self):
        r = self.say(
            "Find a 30 minute slot today morning",
            {"action": "find", "date": day(0), "window": "morning", "minutes": 30},
        )
        now = datetime.now(IST)
        for s in r.get("result", {}).get("slots", []):
            self.assertGreaterEqual(datetime.fromisoformat(s["starts_at"]), now)

    # QA-04 (P1): duplicate titles made both meetings uncancellable
    def test_duplicate_titles_are_disambiguated_by_time(self):
        self.book("Meeting", day(1), "18:00")
        self.book("Meeting", day(1), "19:00")
        r = self.say(
            "Cancel the 7 PM meeting tomorrow",
            {"action": "cancel", "target": "Meeting", "date": day(1), "time": "19:00"},
        )
        self.assertEqual(r["status"], "confirm", r)
        self.assertTrue(
            r["proposal"]["arguments"]["starts_at"].startswith(day(1) + "T19:00")
        )

    def test_duplicate_titles_without_time_ask_with_times(self):
        self.book("Meeting", day(1), "18:00")
        self.book("Meeting", day(1), "19:00")
        r = self.say("Cancel Meeting", {"action": "cancel", "target": "Meeting"})
        self.assertEqual(r["status"], "clarify")
        self.assertIn("6 PM", r["message"])
        self.assertIn("7 PM", r["message"])

    # QA-05 (P1): "Cancel that, I changed my mind" while a proposal is pending
    def test_cancel_that_discards_pending_proposal(self):
        self.say(
            "Book Sync tomorrow at 7 PM",
            {
                "action": "book",
                "title": "Sync",
                "date": day(1),
                "time": "19:00",
                "minutes": 30,
            },
        )
        self.planner.reset_mock()
        r = self.say("Cancel that. I changed my mind.")
        self.assertEqual(r["status"], "completed")
        self.assertIn("Nothing changed", r["message"])
        self.planner.assert_not_awaited()

    # QA-06 (P1): booking copied an existing calendar title
    def test_title_must_be_spoken_by_user(self):
        r = self.say(
            "Book a meeting with Rahul tomorrow at three pm for thirty minutes.",
            {
                "action": "book",
                "title": "1:1 with Rahul",
                "guests": ["Rahul"],
                "date": day(1),
                "time": "15:00",
                "minutes": 30,
            },
        )
        self.assertEqual(r["proposal"]["arguments"]["title"], "Meeting with Rahul")

    # QA-07 (P1): correction right after approval lost the context
    def test_correction_after_approval_moves_the_new_meeting(self):
        self.book("Sync with Priya", day(2), "17:00")
        r = self.say("Actually, make that 6 PM", {"action": "book", "time": "18:00"})
        self.assertEqual(r["status"], "confirm", r)
        self.assertEqual(r["proposal"]["tool"], "reschedule_appointment")
        args = r["proposal"]["arguments"]
        self.assertEqual(args["title"], "Sync with Priya")
        self.assertTrue(args["starts_at"].startswith(day(2) + "T18:00"))

    # QA-08 (P2): suggestions ran to midnight and beyond
    def test_suggestions_stay_within_working_hours(self):
        r = self.say(
            "Find a 3 hour slot tomorrow evening",
            {"action": "find", "date": day(1), "window": "evening", "minutes": 180},
        )
        for s in r.get("result", {}).get("slots", []):
            end = datetime.fromisoformat(s["ends_at"])
            self.assertEqual(end.date().isoformat(), day(1))
            self.assertLessEqual(end.hour * 60 + end.minute, 21 * 60)

    # QA-09 (P1): a provider failure still consumed one of the 30 turns
    def test_provider_rate_limit_refunds_the_turn(self):
        response = httpx.Response(429, request=httpx.Request("POST", "https://x"))
        self.planner.side_effect = httpx.HTTPStatusError(
            "rate", request=response.request, response=response
        )
        r = self.client.post(
            "/review/guest/chat",
            headers=self.h,
            json={"message": "list", "request_id": "z"},
        )
        self.assertEqual(r.status_code, 429)
        g = guest.sessions[self.h["Authorization"].split()[1]]
        self.assertEqual(g.remaining["chat"], guest.LIMITS["chat"])

    def test_ambiguous_attendee_ignores_guessed_title(self):
        r = self.say(
            "Cancel my meeting with Rahul",
            {"action": "cancel", "target": "1:1 with Rahul"},
        )
        self.assertEqual(r["status"], "clarify")
        self.assertNotIn("proposal", r)

    def rahul(self, clock="15:00", minutes=14):
        self.say(
            "Book a meeting with Rahul",
            {
                "action": "book",
                "date": day(1),
                "time": clock,
                "minutes": minutes,
                "guests": ["Rahul"],
            },
        )
        return self.approve()["result"]

    def test_duration_phrases_after_approval(self):
        original = self.rahul()
        self.planner.reset_mock()
        for phrase in (
            "Change the meeting with Rahul to one hour.",
            "Change the tomorrow meeting with Rahul to one hour.",
            "Okay, now change the duration to one hour.",
            "Change that to one hour",
        ):
            change = self.say(phrase)
            args = change["proposal"]["arguments"]
            self.assertEqual(args["id"], original["id"])
            self.assertTrue(args["ends_at"].startswith(day(1) + "T16:00"))
            self.say("Reject proposal")
        self.assertIn(original, self.rows())
        self.planner.assert_not_awaited()

    def test_two_named_meetings_and_option(self):
        first = self.rahul()
        second = self.rahul("17:30", 30)
        result = self.say("Change the meeting with Rahul tomorrow to one hour")
        self.assertEqual(result["status"], "clarify")
        self.assertIn("5:30 PM", result["message"])
        proposal = self.say("I choose second option")
        self.assertEqual(proposal["proposal"]["arguments"]["id"], second["id"])
        self.approve()
        self.assertIn(first, self.rows())
        again = self.say("Okay, now change the duration to one hour.")
        self.assertIn("already 60", again["message"])
        self.assertNotIn("proposal", again)

    def test_add_to_recent_meeting(self):
        original = self.rahul()
        change = self.say("Okay, with thirty minutes up with Priya, include Priya.")
        args = change["proposal"]["arguments"]
        self.assertEqual(args["id"], original["id"])
        self.assertEqual(args["member_ids"], ["Rahul", "Priya"])
        self.assertIn("T15:30", args["ends_at"])
        self.assertIn(original, self.rows())
        self.approve()
        self.assertIn(args, self.rows())
        change = self.say("Okay, now change the duration to one hour.")
        self.assertEqual(
            change["proposal"]["arguments"]["member_ids"], ["Rahul", "Priya"]
        )

    def test_voice_charges_only_success(self):
        from deploy.voice import UnclearSpeech

        g = guest.sessions[self.h["Authorization"].split()[1]]
        headers = {**self.h, "Content-Type": "audio/wav"}

        def clip():
            return self.client.post("/review/voice", headers=headers, content=b"audio")

        with patch.object(interface, "speech", side_effect=UnclearSpeech("no_words")):
            self.assertEqual(clip().status_code, 422)
        self.assertEqual(g.remaining["voice"], 60)
        with patch.object(interface, "speech", return_value="hello"):
            self.assertEqual(clip().status_code, 200)
        self.assertEqual(g.remaining["voice"], 59)
        g.remaining["voice"] = 0
        self.assertEqual(clip().json()["code"], "guest_voice_limit")
        self.assertEqual(len(guest.calls), 2)

    def test_change_that_to_one_hour(self):
        self.say(
            "Book a meeting with Rahul",
            {
                "action": "book",
                "guests": ["Rahul"],
                "date": day(1),
                "time": "15:00",
                "minutes": 30,
            },
        )
        original = self.approve()["result"]
        before = self.rows()
        self.planner.reset_mock()
        change = self.say("Change that to one hour.", {"action": "book", "minutes": 60})
        self.assertEqual(change["status"], "confirm", change)
        self.planner.assert_not_awaited()
        self.assertEqual(change["proposal"]["tool"], "reschedule_appointment")
        args = change["proposal"]["arguments"]
        for key in ("id", "title", "member_ids", "starts_at"):
            self.assertEqual(args[key], original[key])
        self.assertTrue(args["ends_at"].startswith(day(1) + "T16:00"))
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.approve()["status"], "completed")
        self.assertEqual(len(self.rows()), len(before))
        self.assertIn(args, self.rows())

    def test_duration_conflict_does_not_change_booking(self):
        self.book("Review", day(1), "15:00")
        before = self.rows()
        r = self.say("Make it two hours", {"action": "book", "minutes": 120})
        self.assertEqual(r["status"], "conflict")
        self.assertNotIn("proposal", r)
        self.assertEqual(self.rows(), before)

    def test_duration_change_after_new_conversation_needs_target(self):
        self.book("Review", day(1), "15:00")
        self.sid = None
        r = self.say("Make it an hour", {"action": "book", "minutes": 60})
        self.assertNotIn("proposal", r)
        self.assertEqual(r["status"], "clarify")

    def test_revise_pending_duration_preserves_title(self):
        self.say(
            "Book Sprint check",
            {
                "action": "book",
                "title": "Sprint check",
                "date": day(1),
                "time": "15:00",
                "minutes": 30,
            },
        )
        r = self.say("Actually, make it an hour.", {"action": "clarify"})
        self.assertEqual(r["proposal"]["tool"], "book_appointment")
        self.assertEqual(r["proposal"]["arguments"]["title"], "Sprint check")
        self.assertIn("T16:00", r["proposal"]["arguments"]["ends_at"])

    def test_duration_is_not_a_title(self):
        for phrase in ("Book a meeting with Rahul for an hour", "Book our meeting"):
            r = self.say(
                phrase,
                {
                    "title": "our",
                    "action": "book",
                    "guests": ["Rahul"],
                    "time": "15:00",
                    "date": day(1),
                    "minutes": 60,
                },
            )
            self.assertEqual(r["proposal"]["arguments"]["title"], "Meeting with Rahul")

    def test_telugu_followup(self):
        r = self.say(
            "Rahul tho repu meeting pettu",
            {"action": "book", "date": day(1), "guests": ["Rahul"]},
        )
        self.assertIn("నిమిషాలు", r["message"])
        r = self.say("30 minutes", {"action": "book", "minutes": 30})
        self.assertIn("గంటలకు", r["message"])

    def test_failed_write_never_publishes_candidate(self):
        r = self.say(
            "Book Sync",
            {"action": "book", "date": day(1), "time": "19:00", "minutes": 30},
        )
        self.assertIn("proposal", r)
        before = self.rows()
        with (
            patch.object(guest, "use_database", True),
            patch.object(
                guest.guest_store, "save", side_effect=guest.psycopg.OperationalError()
            ),
        ):
            self.assertIn("Could not verify", self.approve()["detail"])
        self.assertEqual(self.rows(), before)
        self.assertIn("detail", self.approve())

    def test_expired_start_rechecked_at_approval(self):
        self.say(
            "Book Sync",
            {"action": "book", "date": day(1), "time": "19:00", "minutes": 30},
        )
        before = self.rows()
        with patch.object(guest, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.now(IST) + timedelta(days=2)
            self.assertIn("passed", self.approve()["detail"])
        self.assertEqual(self.rows(), before)

    def test_move_and_cancel_readback(self):
        self.book("Alpha", day(1), "18:00")
        self.say(
            "Move Alpha to tomorrow at 7 PM",
            {"action": "move", "target": "Alpha", "date": day(1), "time": "19:00"},
        )
        moved = self.approve()["result"]
        self.assertIn(moved, self.rows())
        self.assertTrue(moved["starts_at"].startswith(day(1) + "T19:00"))
        self.say("Cancel Alpha", {"action": "cancel", "target": "Alpha"})
        self.assertTrue(self.approve()["result"]["cancelled"])
        self.assertNotIn(moved, self.rows())


if __name__ == "__main__":
    unittest.main()
