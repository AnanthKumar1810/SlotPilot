from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from slotpilot.local_plan import local_plan

NOW = datetime(2026, 12, 17, 10, tzinfo=timezone(timedelta(hours=5, minutes=30)))
TOOLS = dict.fromkeys(
    [
        "book_appointment",
        "check_availability",
        "suggest_slots",
        "cancel_appointment",
        "get_appointment",
        "list_appointments",
        "reschedule_appointment",
        "add_member",
        "remove_member",
    ]
)
WHEN = "tomorrow at 3 PM for 30 minutes"


def test_gated_booking():
    guest = str(uuid4())
    message = f"Book Design review with {guest} {WHEN}"
    step = local_plan(message, TOOLS, [], NOW)
    assert step["tool"] == "check_availability"
    assert step["arguments"]["starts_at"] == "2026-12-18T15:00:00+05:30"
    assert step["arguments"]["member_ids"] == [guest]
    for available in [True, False]:
        result = local_plan(
            message, TOOLS, [step | {"result": {"available": available}}], NOW
        )
        assert result["tool"] == ("book_appointment" if available else "suggest_slots")
        assert result["arguments"]["member_ids"] == [guest]
    assert "clarify" in local_plan(
        f"Book Review {WHEN}", TOOLS, [step | {"result": {"available": True}}], NOW
    )


def test_explicit_identifiers():
    event, guest = map(str, (uuid4(), uuid4()))
    for msg, tool in [
        (f"Cancel {event}", "cancel_appointment"),
        (f"Get {event}", "get_appointment"),
        (f"Reschedule {event} {WHEN}", "reschedule_appointment"),
        (f"Add {guest} to {event}", "add_member"),
        (f"Remove {guest} from {event}", "remove_member"),
    ]:
        response = local_plan(msg, TOOLS, [], NOW)
        assert response["tool"] == tool
        assert response["arguments"]["appointment_id"] == event
    assert local_plan("List my meetings", TOOLS, [], NOW)["tool"] == "list_appointments"
    assert "clarify" in local_plan("List my meetings", {}, [], NOW)


def test_time_boundaries():
    midnight = local_plan(
        "Check availability 2027-01-01 at 12 AM for 45 minutes", TOOLS, [], NOW
    )
    assert midnight["arguments"]["ends_at"] == "2027-01-01T00:45:00+05:30"
    noon = local_plan("Suggest slots today at 12:15 PM for 45 minutes", TOOLS, [], NOW)
    assert noon["arguments"]["starts_at"] == "2026-12-17T12:15:00+05:30"


@pytest.mark.parametrize(
    "message",
    [
        "Cancel it",
        "Book review tomorrow",
        f"Book Review with Ravi {WHEN}",
        "Book Design 2027-02-29 at 4 PM for 30 minutes",
        "Book Design today at 8 AM for 30 minutes",
        f"Cancel and book Review {WHEN}",
    ],
)
def test_ambiguous_request(message):
    assert "clarify" in local_plan(message, TOOLS, [], NOW)
