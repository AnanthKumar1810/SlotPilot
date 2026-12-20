import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from slotpilot.dialogue import IST, resolve, update
from slotpilot.local_plan import local_plan

NOW = datetime(2035, 1, 1, 4, tzinfo=UTC)
ID = str(uuid4())
GUEST = str(uuid4())
BOOK = f"Book Review with {GUEST} tomorrow at 3 PM for 30 minutes"
SLOTS = [
    {"starts_at": "2035-01-02T10:00:00Z", "ends_at": "2035-01-02T10:30:00Z"},
    {"starts_at": "2035-01-02T10:30:00Z", "ends_at": "2035-01-02T11:00:00Z"},
]
EVENT = {"id": ID, "cancelled": False, **SLOTS[0]}


def snapshot(result):
    return json.loads(
        json.dumps(update({}, BOOK, {"status": "completed", "result": result}, NOW))
    )


def test_selection_preserves_guest_and_rechecks_slot():
    state = snapshot({"slots": SLOTS})
    command = resolve("Second one", state, NOW)
    assert command == f"Book Review with {GUEST} 2035-01-02 at 04:00 PM for 30 minutes"
    assert "03:30 PM" in resolve("Book the first one", state, NOW)

    plan = local_plan(command, {"check_availability": {}}, [], NOW.astimezone(IST))
    assert plan["tool"] == "check_availability"
    assert plan["arguments"]["member_ids"] == [GUEST]


def test_unavailable_choices_are_not_substituted():
    state = snapshot({"slots": SLOTS})
    for msg in (
        "third one",
        "second one and cancel it",
        "cancel it",
        "book the fourth",
    ):
        assert resolve(msg, state, NOW) == msg
    assert resolve("second one", state, NOW + timedelta(minutes=15)) == "second one"
    wrong_duration = SLOTS[0] | {"ends_at": SLOTS[1]["ends_at"]}
    assert (
        resolve("first one", snapshot({"slots": [wrong_duration]}), NOW) == "first one"
    )


def test_active_reference_and_explicit_id():
    state = snapshot(EVENT)
    assert resolve("cancel it", state, NOW) == f"cancel {ID}"
    assert (
        resolve("move it to Friday at 4 PM", state, NOW)
        == f"Reschedule {ID} 2035-01-05 at 4 PM for 30 minutes"
    )
    assert (
        resolve("reschedule it tomorrow at 3 PM for 45 minutes", state, NOW)
        == f"Reschedule {ID} tomorrow at 3 PM for 45 minutes"
    )
    assert resolve(f"Remove {GUEST} from it", state, NOW) == f"remove {GUEST} from {ID}"
    assert resolve(f"Cancel {GUEST}", state, NOW) == f"Cancel {GUEST}"
    assert resolve("cancel it", state, NOW + timedelta(hours=1)) == "cancel it"


def test_no_context_after_unverified_or_cancelled_turn():
    state = snapshot(EVENT)
    for result in [
        {"appointments": [EVENT]},
        EVENT | {"cancelled": True},
        {"slots": []},
    ]:
        assert not update(
            state, "List my meetings", {"status": "completed", "result": result}, NOW
        )
    assert not update(state, BOOK, {"status": "unverified", "result": EVENT}, NOW)
    assert update(state, "cancel it", {"status": "confirm"}, NOW) == state


def test_telugu_slot_selection_requires_current_offer_and_exact_intent():
    state = snapshot({"slots": SLOTS})
    for phrase in (
        "రెండో స్లాట్ బుక్ చెయ్యి.",
        "rendu slot book cheyyi.",
        "రెండోది",
        "rendo slot",
        "rendu slot book cheyyu",
        "rendu slot book chey",
    ):
        assert resolve(phrase, state, NOW) == resolve("second one", state, NOW)
        assert resolve(phrase, {}, NOW) == phrase
        assert resolve(phrase, state, NOW + timedelta(minutes=15)) == phrase
    for phrase in (
        "rendu vedi",
        "rendu slots",
        "రెండోది వద్దు",
        "rendo slot and cancel",
        "మూడోది",
    ):
        assert resolve(phrase, state, NOW) == phrase
    assert resolve("మొదటి స్లాట్", state, NOW) == resolve("first one", state, NOW)
