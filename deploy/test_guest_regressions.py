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
        self.assertEqual(r.status_code, 200, r.text)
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

    def test_compound_invalid_length_never_adds_guest(self):
        row = self.rahul()
        for minutes in (0, 1441):
            out = self.say(f"Include Priya and make it {minutes} minutes")
            self.assertEqual(out["status"], "clarify")
            self.assertNotIn("proposal", out)
            self.assertIn(row, self.rows())

    def test_pause_and_list_then_review_same_draft(self):
        self.say(
            f"Book a meeting with Sanjay on {day(5)} at 17:00 for 30 minutes",
            {
                "action": "book",
                "guests": ["Sanjay"],
                "date": day(5),
                "time": "17:00",
                "minutes": 30,
            },
        )
        self.assertEqual(self.say("Hold on")["status"], "clarify")
        self.say("List meetings", {"action": "list"})
        self.assertEqual(
            self.say("Review the draft")["proposal"]["arguments"]["member_ids"],
            ["Sanjay"],
        )
        other = self.say(
            "Book a meeting with Nila", {"action": "book", "guests": ["Nila"]}
        )
        self.assertEqual(other["status"], "clarify")
        self.assertNotIn("proposal", other)

    def test_unclear_turn_and_echo_cannot_repeat_old_card(self):
        intent = {
            "action": "book",
            "guests": ["Mira"],
            "date": day(6),
            "time": "13:00",
            "minutes": 30,
        }
        self.say(f"Meet Mira on {day(6)} at 13:00 for 30 minutes", intent)
        self.assertEqual(self.say("Unclear", intent)["status"], "clarify")
        self.assertEqual(
            self.say("Make it one hour")["proposal"]["arguments"]["ends_at"][11:16],
            "14:00",
        )
        self.assertEqual(self.say("What?", {"action": "clarify"})["status"], "clarify")
        self.assertEqual(
            self.say("Review the draft")["proposal"]["arguments"]["ends_at"][11:16],
            "14:00",
        )

    def test_single_field_speech_rejects_invented_window_and_date(self):
        for phrase in ("Meet Rahul", "Rahul tho meeting pettu"):
            self.assertEqual(
                self.say(
                    phrase, {"action": "find", "window": "morning", "guests": ["Wrong"]}
                )["status"],
                "clarify",
            )
            self.say(
                "madhyahnam moodu gantalaku",
                {"action": "book", "date": day(0), "time": "15:00"},
            )
            self.assertEqual(self.say("muppai aidu nimishalu")["status"], "clarify")
            args = self.say("Repu", {"action": "find", "date": day(2)})["proposal"][
                "arguments"
            ]
            self.assertEqual(args["member_ids"], ["Rahul"])
            self.assertEqual(args["ends_at"][:16], day(1) + "T15:35")
            self.say("Reject proposal")

    def test_spoken_duration_before_date(self):
        self.say("Book a meeting with Rahul", {"action": "book", "guests": ["Rahul"]})
        question = self.say("Thirty five minutes.")
        self.assertIn("35 minutes", question["message"])
        self.assertNotIn("duration", question["message"])
        self.assertEqual(self.planner.await_count, 1)
        proposal = self.say(
            "Tomorrow at three p m", {"action": "book", "date": day(1), "time": "15:00"}
        )
        self.assertIn("T15:35", proposal["proposal"]["arguments"]["ends_at"])

    def test_replacing_spoken_duration(self):
        self.say(
            "He's not my kid. Book a meeting with Rahul",
            {"action": "book", "guests": ["Rahul"]},
        )
        self.say("Thirty-five minutes.")
        proposal = self.say(
            "Tomorrow at three p m for forty five minutes",
            {"action": "book", "date": day(1), "time": "15:00", "minutes": 45},
        )
        self.assertIn("T15:45", proposal["proposal"]["arguments"]["ends_at"])
        self.assertEqual(self.approve()["result"]["member_ids"], ["Rahul"])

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
            f"Book a meeting with Rahul tomorrow at {clock} for {minutes} minutes",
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

    def test_spoken_rahul_chain(self):
        original = self.rahul(minutes=40)
        change = self.say(
            "Schedule a meeting with Rahul. Wait to one hour.",
            {"action": "book", "guests": ["Rahul"], "minutes": 60},
        )
        self.assertEqual(change["proposal"]["arguments"]["id"], original["id"])
        moved = self.approve()["result"]
        self.assertIn("T16:00", moved["ends_at"])
        self.say("List my meetings", {"action": "list"})
        unclear = self.say(
            "Hours include the prayer to this meeting.", {"action": "clarify"}
        )
        self.assertIn("Priya", unclear["message"])
        self.assertNotIn("proposal", unclear)
        change = self.say(
            "Also include the pria.",
            {"action": "move", "target": moved["title"], "guests": ["Rahul", "Pria"]},
        )
        args = change["proposal"]["arguments"]
        self.assertEqual(args["member_ids"], ["Rahul", "Priya"])
        for field in ("id", "starts_at", "ends_at"):
            self.assertEqual(args[field], moved[field])
        self.assertIn(moved, self.rows())
        self.say("Reject proposal")
        self.assertIn(moved, self.rows())
        self.say("Include Priya in this meeting")
        saved = self.approve()["result"]
        self.assertEqual([r for r in self.rows() if r["id"] == original["id"]], [saved])
        self.assertEqual(saved["member_ids"], ["Rahul", "Priya"])
        self.assertNotIn("proposal", self.say("Add Priya again"))
        self.assertNotIn("proposal", self.say("Change that to one hour"))
        self.assertIn(saved, self.rows())

    def test_guests_pending_and_revisions(self):
        self.say(
            "Book a meeting with Rahul tomorrow at 3 PM for 40 minutes",
            {
                "action": "book",
                "guests": ["Rahul"],
                "date": day(1),
                "time": "15:00",
                "minutes": 40,
            },
        )
        revised = self.say("Also invite Priya")
        self.assertEqual(
            revised["proposal"]["arguments"]["member_ids"], ["Rahul", "Priya"]
        )
        row = self.approve()["result"]
        self.say("Change that to one hour")
        updated = self.say("Please add Asha too")
        args = updated["proposal"]["arguments"]
        self.assertEqual(args["id"], row["id"])
        self.assertEqual(args["member_ids"], ["Rahul", "Priya", "Asha"])
        self.assertIn("T16:00", args["ends_at"])
        self.assertIn(row, self.rows())

    def test_mixed_guest_followup(self):
        row = self.rahul()
        for text in (
            "Priya ni kuda add cheyyi",
            "ప్రియను కూడా చేర్చు",
            "priya nu cherchu",
            "Priya ni kuda cherchandi.",
            "Add Priya to that meeting",
            "Add Priya two",
            "priyanni cherchandi",
        ):
            args = self.say(text)["proposal"]["arguments"]
            self.assertEqual(args["member_ids"], ["Rahul", "Priya"])
            self.assertEqual(args["id"], row["id"])
            self.say("Reject proposal")

    def test_repeated_name_and_unclear_compounds(self):
        self.say("Meet Rahul", {"action": "find", "window": "morning"})
        self.say(
            "Meet Rahul", {"action": "find", "guests": ["Wrong"], "window": "morning"}
        )
        self.say("Thirty five minutes")
        self.say("Tomorrow")
        args = self.say("at three pm")["proposal"]["arguments"]
        self.assertEqual(args["member_ids"], ["Rahul"])
        self.approve()
        for key in ("ame nu", "amenu", "andharini", "athanni", "kriyaanu"):
            self.assertEqual(
                self.say("oka gantaki marchi " + key + " cherchu")["status"], "clarify"
            )
            args = self.say("priyanu cherchu")["proposal"]["arguments"]
            self.assertIn("T16:00", args["ends_at"])
            self.say("Reject proposal")

    def test_unclear_addition_holds_duration_without_guessing(self):
        row = self.rahul(minutes=30)
        result = self.say("free ani cherchi oka ganta cheyyi")
        self.assertEqual(result["status"], "clarify")
        self.assertNotIn("proposal", result)
        for phrase in (
            "Ee meeting ki prayer ni cherchu",
            "andarini cherchu",
            "Ame na cherchu",
        ):
            self.assertEqual(self.say(phrase)["status"], "clarify")
        args = self.say("priyanu cherchu")["proposal"]["arguments"]
        self.assertEqual(args["member_ids"], ["Rahul", "Priya"])
        self.assertIn("T16:00", args["ends_at"])
        self.assertEqual(args["id"], row["id"])
        self.assertIn(row, self.rows())
        self.say("Reject proposal")
        self.assertEqual(
            self.say("oka gantaki marchi priyannu cherchu")["proposal"]["arguments"],
            args,
        )

    def test_spelling_correction_updates_generic_title_only(self):
        for title, corrected in (
            ("Call with Naila", "Call with Nila"),
            ("Product review", "Product review"),
        ):
            self.say(
                f"Book {title} tomorrow",
                {
                    "action": "book",
                    "title": title,
                    "guests": ["Naila"],
                    "date": day(1),
                    "time": "15:00",
                    "minutes": 30,
                },
            )
            args = self.say("Spell the name N I L A.")["proposal"]["arguments"]
            self.assertEqual(args["title"], corrected)
            self.say("Reject proposal")

    def test_ambiguous_spoken_suffix(self):
        self.say(
            "Book meeting with Priyan tomorrow at 6 PM for 30 minutes",
            {
                "action": "book",
                "guests": ["Priyan"],
                "date": day(1),
                "time": "18:00",
                "minutes": 30,
            },
        )
        self.approve()
        self.rahul()
        self.assertEqual(self.say("Priyanni cherchu")["status"], "clarify")

    def test_draft_spelling_correction_retains_time_and_requires_approval(self):
        before = self.rows()
        self.say(
            "Book a meeting with Naila tomorrow at three PM for 30 minutes",
            {
                "action": "book",
                "guests": ["Naila"],
                "date": day(1),
                "time": "15:00",
                "minutes": 30,
            },
        )
        body, data = self.last
        stale = dict(body, session_id=data["session_id"], approval=data["proposal"])
        corrected = self.say("Spell the name N I L A.")["proposal"]["arguments"]
        self.assertEqual(corrected["member_ids"], ["Nila"])
        self.assertEqual(corrected["title"], "Meeting with Nila")
        self.assertEqual(
            corrected["starts_at"], data["proposal"]["arguments"]["starts_at"]
        )
        self.assertEqual(
            self.client.post(
                "/review/guest/chat", headers=self.h, json=stale
            ).status_code,
            409,
        )
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.say("Peru NIL A.")["proposal"]["arguments"], corrected)
        self.assertEqual(self.approve()["result"]["member_ids"], ["Nila"])
        self.assertEqual(self.say("Spell the name M I R A")["status"], "clarify")

    def test_recorded_duration_corrections_keep_approved_id(self):
        row = self.rahul(minutes=30)
        for transcript, expected in (
            ("Extended by fifteen minutes", "15:45"),
            ("Avunu kani oka ganta cheyyi", "16:00"),
            ("oka gantacheyi.", "16:00"),
            ("oka gantaki marchu", "16:00"),
            ("muppai aidu nimishalaku marchu.", "15:35"),
            ("Aguu nalabai aidu nimishalu cheyyi", "15:45"),
            ("Rahul meeting nalabai aidu nimishalu cheyyi.", "15:45"),
            ("Inko padhenenu nimishalu penchu", "15:45"),
            ("పది నిమిషాలు తగ్గించు", "15:20"),
            ("padi nimishalu thagginchu", "15:20"),
            ("ఆగు నలభై ఐదు నిమిషాలు చేయి", "15:45"),
        ):
            args = self.say(transcript)["proposal"]["arguments"]
            self.assertEqual(args["id"], row["id"])
            self.assertEqual(args["starts_at"], row["starts_at"])
            self.assertIn("T" + expected, args["ends_at"])
            self.say("Reject proposal")
        self.assertIn(row, self.rows())

    def test_gnani_joined_duration_and_uncertain_name(self):
        row = self.rahul()
        edit = self.say("oka gantache")["proposal"]["arguments"]
        self.assertEqual(edit["id"], row["id"])
        self.assertIn("T16:00", edit["ends_at"])
        self.say("Reject proposal")
        for phrase in ("kriyaanu cherchu", "kriya nu cherchu", "kriyaa ni cherchu"):
            unclear = self.say(phrase)
            self.assertEqual(unclear["status"], "clarify")
            self.assertNotIn("proposal", unclear)
        self.assertIn(row, self.rows())
        retry = self.say("Include Priya")["proposal"]["arguments"]
        self.assertEqual(retry["member_ids"], ["Rahul", "Priya"])

    def test_joined_suffix_respects_exact_name(self):
        self.say("Meet Priyanu", {"action": "book", "guests": ["Priyanu"]})
        self.say("priyanu cherchu")
        current = guest.sessions[self.h["Authorization"].split()[1]]
        self.assertEqual(current.draft["guests"], ["Priyanu"])
        self.say("Reject proposal")
        self.rahul()
        for phrase, expected in (
            ("priyanu cherchu", "Priya"),
            ("priyani kuda add cheyyi", "Priya"),
            ("Include Priyanu", "Priyanu"),
            ("Bhanu cherchu", "Bhanu"),
        ):
            proposal = self.say(phrase)["proposal"]
            self.assertEqual(proposal["arguments"]["member_ids"], ["Rahul", expected])
            self.say("Reject proposal")

    def test_no_op_and_unrelated_change(self):
        row = self.rahul()
        for unclear in ("Include everyone", "Add tomorrow"):
            self.assertEqual(self.say(unclear)["status"], "clarify")
        res = self.say(
            "Change the invite",
            {
                "action": "move",
                "target": row["title"],
                "date": day(1),
                "time": "15:00",
                "minutes": 14,
            },
        )
        self.assertNotIn("proposal", res)
        self.assertNotIn("proposal", self.say("Add Priya to the meeting with Sanjay"))
        self.assertIn(row, self.rows())

    def test_stale_proposal_and_member_isolation(self):
        row = self.rahul(minutes=40)
        old = self.say("Make it one hour")
        stale = dict(self.last[0], session_id=self.sid, approval=old["proposal"])
        revised = self.say("Also include the pria")
        self.assertEqual(
            self.client.post(
                "/review/guest/chat", headers=self.h, json=stale
            ).status_code,
            409,
        )
        self.assertIn(row, self.rows())
        self.assertEqual(self.approve()["result"], revised["proposal"]["arguments"])
        self.assertIn("detail", self.approve())
        self.say("Add Asha")
        fresh = self.say(
            "Book another meeting with Ravi", {"action": "book", "guests": ["Ravi"]}
        )
        self.assertEqual(fresh["status"], "clarify")
        self.assertNotIn("proposal", fresh)
        self.assertEqual(self.say("Add Priya")["status"], "clarify")
        new = self.say(
            "Tomorrow at six",
            {"action": "book", "date": day(1), "time": "18:00", "minutes": 30},
        )
        self.assertEqual(new["proposal"]["arguments"]["member_ids"], ["Ravi", "Priya"])
        self.assertNotIn("id", new["proposal"]["arguments"])

    def test_ambiguous_named_add_and_wrong_name(self):
        self.rahul()
        self.rahul("17:30")
        change = self.say("Add Priya to the meeting with Rahul")
        self.assertEqual(change["status"], "clarify")
        self.assertNotIn("proposal", change)
        selected = self.say("second")
        self.assertEqual(
            selected["proposal"]["arguments"]["member_ids"], ["Rahul", "Priya"]
        )
        self.assertEqual(selected["proposal"]["tool"], "reschedule_appointment")

    def test_pending_cancel_and_ambiguous_duration(self):
        self.rahul()
        self.say("Cancel Client call", {"action": "cancel", "target": "Client call"})
        self.assertEqual(self.say("Include Priya")["status"], "clarify")
        self.rahul("17:30")
        self.assertEqual(
            self.say("Change the meeting with Rahul tomorrow to one hour")["status"],
            "clarify",
        )
        for text in ("Include Priya", "priya nu cherchu", "Priya ni kuda cherchandi"):
            self.assertEqual(self.say(text)["status"], "clarify")
        selected = self.say("second")
        self.assertIn("T17:30", selected["proposal"]["arguments"]["starts_at"])
        self.assertEqual(selected["proposal"]["arguments"]["member_ids"], ["Rahul"])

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
            "Book a meeting with Rahul tomorrow at 3 PM for 30 minutes",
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
