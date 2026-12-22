from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from slotpilot.scheduling import Conflict, NotFound, book, cancel, get, reschedule

START = datetime(2035, 5, 1, 10, tzinfo=UTC)
END = START + timedelta(hours=1)
LATER = END + timedelta(hours=1)


def test_book_and_read(conn, users):
    a, b, c = users
    row = book(conn, a, " Review ", START, END, [b, c])
    assert row["title"] == "Review"
    assert row["member_ids"] == sorted([b, c])
    assert row == get(conn, a, row["id"])


def test_cross_organizer_access(conn, users):
    a, b, _ = users
    row = book(conn, a, "Private", START, END, [b])
    for fn, args in [(get, ()), (reschedule, (END, LATER)), (cancel, ())]:
        with pytest.raises(NotFound):
            fn(conn, b, row["id"], *args)
    assert get(conn, a, row["id"]) == row


def test_conflict_is_atomic_and_cancellation_releases_slot(conn, users):
    a, b, c = users
    key = book(conn, a, "Design", START, END, [b])["id"]
    with pytest.raises(Conflict):
        book(conn, c, "Other", START, END, [b])
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM appointments WHERE organizer_id=%s", (c,)
        ).fetchone()["n"]
        == 0
    )
    assert cancel(conn, a, key)["cancelled"]
    assert cancel(conn, a, key)["cancelled"]
    with pytest.raises(Conflict):
        reschedule(conn, a, key, END, LATER)
    book(conn, c, "Other", START, END, [a, b])


def test_reschedule_rollback_then_success(conn, users):
    a, b, c = users
    meeting = book(conn, a, "One", START, END, [b])
    other = book(conn, c, "Two", END, LATER, [b])
    with pytest.raises(Conflict):
        reschedule(conn, a, meeting["id"], END, LATER)
    assert get(conn, a, meeting["id"]) == meeting
    cancel(conn, c, other["id"])
    assert reschedule(conn, a, meeting["id"], END, LATER)["starts_at"] == END
    book(conn, b, "Free", START, END, [])
    with pytest.raises(Conflict):
        book(conn, b, "Busy", END, LATER, [])


def test_invalid_requests(conn, users):
    a, b, _ = users
    for members in [[a], [b, b], [uuid4()]]:
        with pytest.raises(ValueError):
            book(conn, a, "Review", START, END, members)
    for title, start in [(" ", START), ("X", END), ("X", START.replace(tzinfo=None))]:
        with pytest.raises(ValueError):
            book(conn, a, title, start, END, [])
    book(conn, a, "Valid", START, END, [])


def test_cancelled_takes_precedence_over_unchanged_time(conn, users):
    a, b, _ = users
    uid = book(conn, a, "Review", START, END, [b])["id"]
    with pytest.raises(Conflict, match="already at this time"):
        reschedule(conn, a, uid, START, END)
    cancel(conn, a, uid)
    for start, end in [(START, END), (END, LATER)]:
        with pytest.raises(Conflict, match="Cannot reschedule a cancelled appointment"):
            reschedule(conn, a, uid, start, end)
    with pytest.raises(NotFound):
        reschedule(conn, b, uid, START, END)


def test_appointment_limit_does_not_shorten_availability(conn, users):
    from slotpilot.availability import availability

    a, _, _ = users
    day = timedelta(days=1)
    over = day + timedelta(microseconds=1)
    availability(conn, a, START, START + 31 * day, [])
    with pytest.raises(ValueError, match="24 hours"):
        book(conn, a, "Long", START, START + over, [])
    meeting = book(conn, a, "Day", START, START + day, [])
    with pytest.raises(ValueError, match="24 hours"):
        reschedule(conn, a, meeting["id"], END, END + over)
    assert get(conn, a, meeting["id"]) == meeting
    assert reschedule(conn, a, meeting["id"], END, END + day)["ends_at"] == END + day


def test_only_participant_foreign_keys_are_translated(conn, users):
    from psycopg.errors import ForeignKeyViolation

    from slotpilot.scheduling import _write

    a, _, _ = users
    for actor, guests in [(uuid4(), []), (a, [uuid4()])]:
        with pytest.raises(ValueError, match="Unknown participant"):
            book(conn, actor, "Review", START, END, guests)
    # A missing appointment indicates inconsistent data, not an unknown guest.
    with pytest.raises(ForeignKeyViolation):
        with _write(conn):
            conn.execute(
                """INSERT INTO reservations (appointment_id, user_id, starts_at, ends_at)
                   VALUES (%s, %s, %s, %s)""",
                (uuid4(), a, START, END),
            )
