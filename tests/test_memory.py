"""Actor isolation, durable replay, lease recovery and approval integrity."""

from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from slotpilot.memory import begin, finish, session
from slotpilot.scheduling import Conflict, NotFound


def test_owner_reconnect_and_replay(dsn, committed):
    a, b, _ = committed
    key = uuid4()
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        sid, _, _ = begin(db, a, None, key, "List")
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        with pytest.raises(Conflict):
            begin(db, a, sid, uuid4(), "Another")
        response = {
            "status": "completed",
            "trace": [{"tool": "list_appointments", "outcome": "ok"}],
        }
        finish(db, a, sid, key, {"last": "a"}, response)
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        assert begin(db, a, None, key, "List") == (sid, {"last": "a"}, response)
        assert session(db, a, sid)["turns"][0]["response"] == response
        with pytest.raises(NotFound):
            session(db, b, sid)
        with pytest.raises(NotFound):
            begin(db, b, sid, uuid4(), "List")
        assert begin(db, b, None, key, "List")[0] != sid
        with pytest.raises(Conflict):
            begin(db, a, sid, key, "Different")


def test_approval_requires_latest_exact_proposal(conn, users):
    actor = users[0]
    key = uuid4()
    proposal = {
        "tool": "cancel_appointment",
        "arguments": {"appointment_id": str(uuid4())},
    }
    with pytest.raises(Conflict):
        begin(conn, actor, None, key, "Cancel", proposal)
    sid, _, _ = begin(conn, actor, None, key, "Cancel")
    preview = {"status": "confirm", "proposal": proposal}
    finish(conn, actor, sid, key, {}, preview)
    with pytest.raises(Conflict):
        begin(conn, actor, sid, key, "Cancel", {"tool": "other"})
    assert begin(conn, actor, None, key, "Cancel", proposal) == (sid, {}, None)
    done = {"status": "completed"}
    finish(conn, actor, sid, key, {}, done)
    assert begin(conn, actor, None, key, "Cancel", proposal)[2] == done
    rows = session(conn, actor, sid)["turns"]
    assert [r["response"] for r in rows] == [preview, done]


def test_intervening_turn_invalidates_approval(conn, users):
    actor = users[0]
    key = uuid4()
    proposal = {"tool": "cancel_appointment"}
    sid, _, _ = begin(conn, actor, None, key, "Cancel")
    finish(conn, actor, sid, key, {}, {"status": "confirm", "proposal": proposal})
    other = uuid4()
    begin(conn, actor, sid, other, "List")
    finish(conn, actor, sid, other, {}, {"status": "completed"})
    with pytest.raises(Conflict):
        begin(conn, actor, sid, key, "Cancel", proposal)


def test_expired_turn_cannot_overwrite_newer_state(conn, users):
    actor = users[0]
    key = uuid4()
    old = uuid4()
    sid, _, _ = begin(conn, actor, None, old, "Previous")
    finish(
        conn, actor, sid, old, {"active": {"id": str(uuid4())}}, {"status": "completed"}
    )
    begin(conn, actor, sid, key, "Book")
    conn.execute(
        "UPDATE chat_turns SET lease_until=clock_timestamp() WHERE session_id=%s AND finished_at IS NULL",
        (sid,),
    )
    assert begin(conn, actor, None, key, "Book")[2]["status"] == "unverified"
    assert session(conn, actor, sid)["state"] == {}
    new = uuid4()
    begin(conn, actor, sid, new, "List")
    with pytest.raises(Conflict):
        finish(conn, actor, sid, key, {"stale": True}, {"status": "completed"})
    finish(conn, actor, sid, new, {"good": True}, {"status": "completed"})
    assert session(conn, actor, sid)["state"] == {"good": True}


def test_draft_persists_without_implicit_permission(conn, users):
    actor = users[0]
    sid, _, _ = begin(conn, actor, None, uuid4(), "Book")
    rid = conn.execute(
        "SELECT request_id FROM chat_turns WHERE actor=%s AND session_id=%s",
        (actor, sid),
    ).fetchone()["request_id"]
    proposal = {"tool": "book_appointment", "arguments": {"title": "Review"}}
    draft = {"proposal": proposal, "target": None}
    finish(
        conn,
        actor,
        sid,
        rid,
        {"draft": draft},
        {"status": "confirm", "proposal": proposal},
    )
    recent = []
    _, state, _ = begin(conn, actor, sid, uuid4(), "Change title", recent=recent)
    assert state == {"draft": draft} and recent[-1]["response"]["proposal"] == proposal
