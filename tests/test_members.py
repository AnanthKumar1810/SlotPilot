from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from slotpilot.members import add_member, list_appointments, remove_member
from slotpilot.scheduling import Conflict, NotFound, book, cancel, get, reschedule

START = datetime(2036, 2, 1, 10, tzinfo=UTC)
END = START + timedelta(hours=1)
LATER = END + timedelta(hours=1)


def test_guest_follows_reschedule_and_removal_frees_slot(conn, users):
    a, b, c = users
    key = book(conn, a, "Review", START, END, [b])["id"]
    assert add_member(conn, a, key, c)["member_ids"] == sorted([b, c])
    reschedule(conn, a, key, END, LATER)
    with pytest.raises(Conflict):
        book(conn, c, "Busy", END, LATER, [])
    assert remove_member(conn, a, key, c)["member_ids"] == [b]
    book(conn, c, "Free", END, LATER, [])


def test_guest_failure_rolls_back(conn, users):
    a, b, c = users
    row = book(conn, a, "Review", START, END, [b])
    book(conn, c, "Busy", START, END, [])
    for guest in (b, c):
        with pytest.raises(Conflict):
            add_member(conn, a, row["id"], guest)
    with pytest.raises(ValueError):
        add_member(conn, a, row["id"], uuid4())
    with pytest.raises(NotFound):
        remove_member(conn, a, row["id"], c)
    assert get(conn, a, row["id"]) == row


@pytest.mark.parametrize("operation", [add_member, remove_member])
def test_guest_permissions_and_cancellation(conn, users, operation):
    a, b, c = users
    row = book(conn, a, "Private", START, END, [b])
    key = row["id"]
    with pytest.raises(NotFound):
        operation(conn, b, key, c)
    with pytest.raises(ValueError):
        operation(conn, a, key, a)
    assert get(conn, a, key) == row
    cancel(conn, a, key)
    with pytest.raises(Conflict):
        operation(conn, a, key, b if operation is remove_member else c)


def test_capacity(conn, users):
    a, b, c = users
    guests = [uuid4() for _ in range(49)]
    conn.execute(
        """INSERT INTO users(id, email)
           SELECT id, id::text || '@example.org' FROM unnest(%s::uuid[]) AS t(id)""",
        (guests,),
    )
    key = book(conn, a, "Full", START, END, guests)["id"]
    assert len(add_member(conn, a, key, b)["member_ids"]) == 50
    with pytest.raises(Conflict):
        add_member(conn, a, key, c)
    remove_member(conn, a, key, b)
    assert c in add_member(conn, a, key, c)["member_ids"]


def test_list_scope_order_pagination_and_cancellation(conn, users):
    a, b, c = users
    second = book(conn, a, "Later", END, LATER, [c])
    first = book(conn, a, "Earlier", START, END, [b, c])
    book(conn, b, "Other", END, LATER, [])
    assert list_appointments(conn, a) == [first, second]
    assert list_appointments(conn, c) == []
    assert list_appointments(conn, a, limit=1, offset=1) == [second]
    cancelled = cancel(conn, a, first["id"])
    assert list_appointments(conn, a) == [second]
    assert list_appointments(conn, a, include_cancelled=True) == [cancelled, second]


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**63}]
)
def test_page_bounds(conn, users, params):
    with pytest.raises(ValueError):
        list_appointments(conn, users[0], **params)


def test_participant_view_and_leave(conn, users):
    a, b, c = users
    event = book(conn, a, "Shared", START, END, [b])
    assert get(conn, b, event["id"], invited=True) == event
    assert list_appointments(conn, b, invited=True) == [event]
    with pytest.raises(NotFound):
        remove_member(conn, c, event["id"], c)
    assert remove_member(conn, b, event["id"], b)["member_ids"] == []
    assert list_appointments(conn, b, invited=True) == []
    assert book(conn, b, "Free", START, END, [])["organizer_id"] == b
