from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from slotpilot.availability import availability
from slotpilot.scheduling import book, cancel


def at(minutes):
    return datetime(2035, 1, 1, 10, tzinfo=UTC) + timedelta(minutes=minutes)


def slot(first, last):
    return {"starts_at": at(first), "ends_at": at(last)}


def test_common_free_time_and_privacy(conn, users):
    actor, guest, other = users
    book(conn, actor, "Organizer event", at(30), at(55), [])
    book(conn, other, "Private", at(45), at(70), [guest])
    book(conn, other, "Unrelated", at(70), at(90), [])
    assert availability(conn, actor, at(0), at(135), [guest]) == {
        "available": False,
        "slots": [slot(0, 30), slot(70, 100), slot(100, 130)],
    }


def test_spanning_event_and_cancel(conn, users):
    actor, guest, _ = users
    event = book(conn, guest, "Private", at(-5), at(90), [])
    assert availability(conn, actor, at(0), at(60), [guest]) == {
        "available": False,
        "slots": [],
    }
    cancel(conn, guest, event["id"])
    assert availability(conn, actor, at(0), at(60), [guest], 15, 2) == {
        "available": True,
        "slots": [slot(0, 15), slot(15, 30)],
    }


def test_half_open_utc_and_short_window(conn, users):
    actor, guest, _ = users
    book(conn, actor, "Earlier", at(-20), at(0), [])
    book(conn, guest, "Later", at(20), at(40), [])
    start = at(0).astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert availability(conn, actor, start, at(20), [guest]) == {
        "available": True,
        "slots": [],
    }
    result = availability(conn, actor, start, at(20), [guest], 20)
    assert result == {"available": True, "slots": [slot(0, 20)]}
    assert result["slots"][0]["starts_at"].tzinfo == UTC


def test_availability_validation(conn, users):
    actor, guest, _ = users
    for members in [[actor], [guest, guest], [uuid4()], [uuid4() for _ in range(51)]]:
        with pytest.raises(ValueError):
            availability(conn, actor, at(0), at(60), members)
    for end in [at(0), at(-1), at(5).replace(tzinfo=None), at(31 * 1440 + 1)]:
        with pytest.raises(ValueError):
            availability(conn, actor, at(0), end, [])
    for duration, limit in [(0, 5), (1441, 5), (True, 5), (5, 0), (5, 21), (5, 1.5)]:
        with pytest.raises(ValueError):
            availability(conn, actor, at(0), at(60), [], duration, limit)
