"""Run with python -m deploy.conversation_matrix and a dedicated *_test DATABASE_URL.
Requires Node 22+ and the project dependencies. Real HTTP handlers and PostgreSQL,
controlled intent extraction and final transcripts. No external providers or audio.
"""

import json
import multiprocessing as mp
import os
import subprocess
from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import psycopg
from starlette.applications import Starlette
from starlette.testclient import TestClient

from . import guest, interface, memory


def worker(pipe, out):
    os.environ.update(AGENT_MODEL_KEY="mock", GNANI_API_KEY="mock")
    guest.use_database = True
    with TestClient(
        Starlette(routes=interface.routes), base_url="https://example.test"
    ) as c:
        while cmd := pipe.recv():
            op, key, cookie, payload, plan = cmd
            c.cookies.clear()
            if cookie:
                c.cookies.set(memory.COOKIE, cookie)
            headers = {"X-SlotPilot": "guest", "Authorization": "Bearer " + key}
            if op == "context":
                g = guest.sessions[key]
                out.send((200, memory.context(g, payload), cookie))
                continue
            if isinstance(plan, int):
                failure = httpx.HTTPStatusError(
                    "unavailable",
                    request=httpx.Request("POST", "https://example.test"),
                    response=httpx.Response(plan),
                )
                guest.plan = AsyncMock(side_effect=failure)
            else:
                guest.plan = AsyncMock(return_value=plan or {"action": "clarify"})
            r = c.request(
                "GET" if op == "calendar" else "POST",
                "/review/guest" + ("/" + op if op else ""),
                json=payload,
                headers=headers,
            )
            out.send((r.status_code, r.json(), c.cookies.get(memory.COOKIE, "")))


def by_id(rows):
    indexed = {r["id"]: r for r in rows}
    assert len(indexed) == len(rows), "duplicate appointment ID"
    return indexed


class Run:
    key = cookie = ""
    sid = pending = None
    restarted = False

    def __init__(self, mode):
        self.mode = mode
        self.start()
        self.open()
        self.initial = self.rows()
        if mode != "off":
            self.rpc("memory", {"action": "save", "minutes": 0, "start": 8, "end": 21})
            assert self.cookie
        self.day = (datetime.now(guest.IST).date() + timedelta(days=5)).isoformat()

    def start(self):
        ctx = mp.get_context(
            "fork" if "fork" in mp.get_all_start_methods() else "spawn"
        )
        end, self.pipe = ctx.Pipe(False)
        self.recv, out = ctx.Pipe(False)
        self.proc = ctx.Process(target=worker, args=(end, out), daemon=True)
        self.proc.start()
        end.close()
        out.close()

    def stop(self):
        self.pipe.send(None)
        self.proc.join(10)
        self.pipe.close()
        self.recv.close()
        assert self.proc.exitcode == 0

    def rpc(self, op, payload=None, plan=None, status=200):
        self.pipe.send((op, self.key, self.cookie, payload, plan))
        assert self.recv.poll(20), op
        code, data, self.cookie = self.recv.recv()
        assert code == status, (op, code, data)
        return data

    def open(self):
        d = self.rpc("", status=201)
        self.key = d["access"]
        self.sid = d["session_id"]
        self.pending = d["pending"]
        return d

    def checkpoint(self):
        if self.mode != "restart":
            return
        old = self.sid, self.pending, self.rows()
        self.stop()
        self.start()
        self.key = ""
        self.sid = self.pending = None
        data = self.open()
        assert data["memory"] and old == (self.sid, self.pending, self.rows())
        self.restarted = True

    def rows(self):
        return by_id(self.rpc("calendar"))

    def say(self, msg, plan=None, status="confirm"):
        before = self.rows()
        p = {"message": msg, "request_id": str(uuid4()), "session_id": self.sid}
        d = self.rpc("chat", p, plan)
        assert d["status"] == status, (msg, d["status"], d["message"])
        self.sid = d["session_id"]
        self.pending = (
            dict(p, session_id=self.sid, approval=d["proposal"])
            if "proposal" in d
            else None
        )
        assert self.rows() == before, msg
        self.last_request = p
        return d

    def approve(self):
        before = self.rows()
        pending = self.pending
        d = self.rpc("chat", pending)
        assert d["status"] == "completed"
        row = d["result"]
        uid = row["id"]
        action = pending["approval"]["tool"]
        assert (uid not in before) == (action == "book_appointment")
        if action == "cancel_appointment":
            assert row["cancelled"]
            del before[uid]
        else:
            assert row == dict(pending["approval"]["arguments"], id=uid)
            before[uid] = row
        assert self.rows() == before
        self.pending = None
        return row

    def expect(self, clock="15:00", minutes=30, people=("Rahul",), uid=None):
        a = self.pending["approval"]["arguments"]
        start = datetime.fromisoformat(self.day + "T" + clock).replace(tzinfo=guest.IST)
        assert a.get("id") == uid and a["member_ids"] == list(people), a
        assert datetime.fromisoformat(
            a["starts_at"]
        ) == start and datetime.fromisoformat(a["ends_at"]) == start + timedelta(
            minutes=minutes
        ), a

    def book(self, name="Rahul", clock="15:00", minutes=30):
        self.say(
            f"Book a new meeting with {name} on {self.day} at {clock} for {minutes} minutes",
            {
                "action": "book",
                "date": self.day,
                "time": clock,
                "minutes": minutes,
                "guests": [name],
            },
        )
        self.expect(clock, minutes, [name])

    def finish(self):
        before = self.rows()
        if self.mode == "restart":
            assert self.restarted
        d = self.open()
        if self.mode == "off":
            assert not d["memory"] and not d["pending"] and not d["history"]
            assert not set(before).intersection(self.rows())
        else:
            assert d["memory"] and self.rows() == before
            secret = self.cookie
            self.rpc("memory", {"action": "clear"})
            self.cookie = secret
            assert not self.open()["memory"]


def fill(r, i):
    fields = {
        "name": ("Meet Rahul", {"guests": ["Rahul"]}),
        "time": ("at three PM", {"time": "15:00"}),
        "date": (r.day, {"date": r.day}),
        "duration": ("Thirty five minutes.", {}),
    }
    order = [
        "name duration date time",
        "name time duration date",
        "name date duration time",
        "name time date duration",
        "name date time duration",
        "name duration time date",
        "date name time duration",
        "time name date duration",
        "date duration time name",
        "time duration name date",
    ][i]
    steps = order.split()
    for j, k in enumerate(steps):
        msg, plan = fields[k]
        out = r.say(
            msg,
            dict(plan, action="book"),
            "clarify" if j < 3 and not (i == 8 and j == 2) else "confirm",
        )
        if j == 1:
            r.checkpoint()
        if k == "duration" and j < 3:
            assert "duration" not in out["message"]
    r.expect(minutes=35)
    r.approve()


def duration(r, i):
    r.book()
    uid = r.approve()["id"]
    r.checkpoint()
    msg, n = [
        ("Change that to one hour", 60),
        ("Wait, make it 45 minutes", 45),
        ("Make the meeting with Rahul forty-five minutes", 45),
        ("Extend it by 15 minutes", 45),
        ("Shorten it by ten minutes", 20),
        ("Make it an hour and a half", 90),
        ("Change that to 35 minutes please", 35),
        ("ఒక గంట చేయి", 60),
        ("oka ganta cheyyi", 60),
        ("Make it half an hour", 30),
    ][i]
    r.say(msg, status="completed" if n == 30 else "confirm")
    if n != 30:
        r.expect(minutes=n, uid=uid)
        r.approve()
    else:
        assert r.rows()[uid]["ends_at"][11:16] == "15:30"


def member(r, i):
    r.book()
    uid = r.approve()["id"]
    r.checkpoint()
    msg = [
        "Include Priya",
        "Priya ni kuda add cheyyi",
        "ప్రియను చేర్చు",
        "Also include the pria.",
        "Invite Priya to it",
        "Can you add Priya too",
        "Add Rahul",
        "Add her",
        "Hours include the prayer to this meeting.",
        "Include everyone",
    ][i]
    if i == 2:
        # Gnani transliterates the same Telugu instruction on the production path.
        for transcript in ("priya nu cherchu", "priyanu cherchu", "priyani cherchandi"):
            r.say(transcript)
            r.expect(people=["Rahul", "Priya"], uid=uid)
            r.say("Reject proposal", status="completed")
            assert r.rows()[uid]["member_ids"] == ["Rahul"]
    r.say(msg, status="completed" if i == 6 else "clarify" if i >= 7 else "confirm")
    if i >= 7:
        r.say("Add Priya")
    if i != 6:
        r.expect(people=["Rahul", "Priya"], uid=uid)
        r.approve()
    else:
        assert r.rows()[uid]["member_ids"] == ["Rahul"]


def combine(r, i):
    r.book("Nila")
    uid = r.approve()["id"] if i % 2 else None
    msg = [
        "Add Priya",
        "Make it one hour",
        "Include Priya and make it one hour",
        "Make it one hour and include Priya",
        "Add Priya",
        "Add Priya",
        "Make it one hour",
        "Make it one hour",
        "Include Priya",
        "Include Priya",
    ][i]
    r.say(msg)
    r.checkpoint()
    if i in (0, 5):
        r.say("Wait, make it an hour as well")
    if i in (1, 6):
        r.say("Include Priya")
    if i in (4, 9):
        r.say("Add Asha")
        r.say("One hour")
    if i in (7, 8):
        r.say("Add Priya" if i == 7 else "60 minutes")
    r.expect(
        minutes=60,
        people=["Nila", "Priya"] + (["Asha"] if i in (4, 9) else []),
        uid=uid,
    )
    r.approve()


def options(r, i):
    r.book("Mira")
    uid = r.approve()["id"]
    if i < 6:
        status = "conflict" if i < 3 else "completed"
        out = r.say(
            "Find times from 3" if i >= 3 else "Book another meeting with Jay at 3",
            {
                "action": "book" if i < 3 else "find",
                "date": r.day,
                "time": "15:00",
                "minutes": 30,
                "guests": ["Jay"],
            },
            status,
        )
        assert len(out["result"]["slots"]) == 3
        r.checkpoint()
        r.say(
            ["first", "I choose second option", "third one", "option 1", "second", "3"][
                i
            ]
        )
        r.expect(["15:30", "16:00", "16:30"][i % 3], people=["Jay"])
    else:
        r.book("Mira", "18:00")
        uid2 = r.approve()["id"]
        r.say(
            "Add Priya to the meeting with Mira"
            if i < 8
            else "Change the meeting with Mira to one hour",
            status="clarify",
        )
        r.checkpoint()
        if i >= 8:
            r.say("priya nu cherchu", status="clarify")
        r.say("second" if i % 2 else "first")
        r.expect(
            "18:00" if i % 2 else "15:00",
            30 if i < 8 else 60,
            ["Mira", "Priya"] if i < 8 else ["Mira"],
            uid2 if i % 2 else uid,
        )
    r.approve()


def guard(r, i):
    r.book()
    old = r.pending
    if i == 0:
        r.approve()
    elif i == 1:
        r.say("Include Priya")
    elif i == 2:
        r.say("Make it an hour")
    elif i == 3:
        r.say("Reject proposal", status="completed")
    elif i == 4:
        r.say("Cancel that. I changed my mind.", status="completed")
    elif i == 5:
        r.book("Nila", "19:00")
    elif i == 6:
        r.sid = None
        r.say("My meetings", {"action": "list"}, "completed")
    elif i == 7:
        old = dict(old, approval={})
    elif i == 8:
        old = dict(old, session_id="other")
    else:
        old = dict(old, request_id="unrelated")
    r.checkpoint()
    before = r.rows()
    r.rpc("chat", old, status=409)
    assert before == r.rows()
    if r.pending:
        r.approve()


def recall(r, i):
    r.book("Nila")
    if i == 0:
        r.say("Reject proposal", status="completed")
    elif i == 1:
        r.say("Make it one hour")
        r.say("no", status="completed")
    elif i == 2:
        r.say("Make it one hour")
    else:
        uid = r.approve()["id"]
        if i in (3, 4, 5, 9):
            r.say("Make it one hour")
            r.approve()
        if i in (4, 6, 7):
            r.say("Add Priya")
            if i != 7:
                r.approve()
            else:
                r.say("Reject proposal", status="completed")
        if i in (5, 8):
            r.say(
                "Cancel meeting with Nila",
                {"action": "cancel", "target": "Meeting with Nila"},
            )
            r.approve()
            assert uid not in r.rows()
        if i == 9:
            r.book("Jay", "19:00", 60)
            r.approve()
    r.checkpoint()
    ctx = r.rpc("context", "Nila")
    if i in (0, 1, 2, 5, 8):
        assert not ctx["related"] and not ctx["frequent_lengths"], ctx
    else:
        assert len(ctx["related"]) == 1, ctx
        assert (
            ctx["frequent_lengths"] == [(60, 2 if i == 9 else 1)]
            if i in (3, 4, 9)
            else ctx["frequent_lengths"] == [(30, 1)]
        )
        if i == 7:
            assert not r.rpc("context", "Priya")["related"]


def long_turn(r, i):
    r.book("Mira")
    a = r.approve()["id"]
    r.book("Nila", "18:00")
    b = r.approve()["id"]
    r.say("List meetings", {"action": "list"}, "completed")
    r.checkpoint()
    if i < 4:
        r.say(
            [
                "Change the meeting with Mira to one hour",
                "Add Priya to the meeting with Mira",
                "Make it an hour",
                "Include Priya",
            ][i]
        )
        r.expect(
            "15:00" if i < 2 else "18:00",
            30 if i % 2 else 60,
            ["Mira" if i < 2 else "Nila"] + (["Priya"] if i % 2 else []),
            a if i < 2 else b,
        )
        r.approve()
    elif i < 6:
        r.say(
            "Cancel my meeting at " + ("3 PM" if i == 4 else "6 PM") + " on " + r.day,
            {"action": "cancel", "date": r.day, "time": "15:00" if i == 4 else "18:00"},
        )
        assert r.pending["approval"]["arguments"]["id"] == (a if i == 4 else b)
        r.approve()
    elif i < 8:
        name = "Mira" if i == 6 else "Nila"
        r.say(
            "Move " + name + " to 8 PM",
            {
                "action": "move",
                "target": "Meeting with " + name,
                "date": r.day,
                "time": "20:00",
            },
        )
        r.expect("20:00", 30, [name], a if i == 6 else b)
        r.approve()
    else:
        r.say("Add Asha")
        r.say("Reject proposal", status="completed")
        r.say("Change that to one hour" if i == 8 else "Invite Priya")
        r.expect(
            "18:00", 60 if i == 8 else 30, ["Nila"] if i == 8 else ["Nila", "Priya"], b
        )
        r.approve()


def recover(r, i):
    if i < 5:
        r.book()
    else:
        r.say("Book Rahul", {"action": "book", "guests": ["Rahul"]}, "clarify")
    r.checkpoint()
    if i % 5 < 3:
        code = [429, 503, 502][i % 5]
        r.rpc(
            "chat",
            {
                "message": "please check availability",
                "session_id": r.sid,
                "request_id": "failure",
            },
            code,
            429 if code == 429 else 503,
        )
    elif i % 5 == 3:
        r.rpc("chat", r.last_request, status=409)
    else:
        r.rpc("chat", {"message": "", "request_id": "empty"}, status=422)
    if i >= 5:
        r.say(
            "At three for thirty minutes on " + r.day,
            {"action": "book", "time": "15:00", "date": r.day, "minutes": 30},
        )
    r.expect()
    r.approve()


def speech(r, i):
    r.book()
    r.checkpoint()
    msg = [
        "I am approving",
        "Accepted.",
        "అంగీకరిస్తున్నాను",
        "approve cheyyi",
        "I approve that.",
        "వద్దు",
        "Don't approve it",
        "Accepted?",
        "yes but change it to one hour",
        "I am approving only if free",
    ][i]
    choice = subprocess.check_output(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {voiceDecision} from './deploy/web/decision.js';const p=JSON.parse(process.argv[2]);console.log(voiceDecision(process.argv[1],p,{proposal:p},false))",
            msg,
            json.dumps(r.pending),
        ],
        text=True,
    ).strip()
    if i == 1:
        # Gnani sometimes transcribes both "Accepted?" and "Accepted."
        # as the same word. Preserve the proposal for an explicit answer.
        assert choice == "clarify" and r.rows() == r.initial
        assert (
            subprocess.check_output(
                [
                    "node",
                    "--input-type=module",
                    "-e",
                    "import {voiceDecision} from './deploy/web/decision.js';const p=JSON.parse(process.argv[1]);console.log(voiceDecision('I accept',p,{proposal:p},false))",
                    json.dumps(r.pending),
                ],
                text=True,
            ).strip()
            == "approve"
        )
        r.approve()
    elif i < 5:
        assert choice == "approve"
        r.approve()
    elif i < 7:
        assert choice == "reject"
        r.say("Reject proposal", status="completed")
    elif i == 8:
        assert choice == "null"
        r.say(msg)
        r.expect(minutes=60)
        r.approve()
    else:
        assert choice == "clarify"
        assert r.rows() == r.initial


if __name__ == "__main__":
    if not __debug__ or not psycopg.conninfo.conninfo_to_dict(
        os.environ["DATABASE_URL"]
    ).get("dbname", "").endswith("_test"):
        raise SystemExit("Enable assertions and use a dedicated *_test database")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        guest.guest_store.initialize(db)
    failed = []
    passed = 0
    for mode in ("off", "on", "restart"):
        for case in (
            fill,
            duration,
            member,
            combine,
            options,
            guard,
            recall,
            long_turn,
            recover,
            speech,
        ):
            for i in range(10):
                r = Run(mode)
                name = f"{mode}/{case.__name__}/{i}"
                try:
                    case(r, i)
                    r.finish()
                    passed += 1
                    print("PASS", name, flush=True)
                except (
                    AssertionError,
                    KeyError,
                    TypeError,
                    ValueError,
                    RuntimeError,
                    subprocess.CalledProcessError,
                ) as exc:
                    import traceback

                    traceback.print_exc()
                    failed.append(name)
                    print("FAIL", name, str(exc)[:120], flush=True)
                finally:
                    r.stop()
    print("Passed", passed, "Failed", len(failed), failed)
    assert passed + len(failed) == 300
    raise SystemExit(bool(failed))
