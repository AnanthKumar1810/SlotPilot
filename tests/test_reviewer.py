from datetime import datetime, timedelta

from slotpilot import dialogue, explicit, reviewer

NOW = datetime(2031, 5, 9, 15, tzinfo=dialogue.IST)
QUERY = "Find a 45-minute slot with Rahul and Priya tomorrow afternoon"


def test_demo_aliases_require_opt_in():
    assert "clarify" in reviewer.search(QUERY, NOW, False)
    for name in ("Rahul", "Alex", "Priya and Alex"):
        assert "clarify" in reviewer.search(QUERY.replace("Priya", name), NOW, True)


def test_window_and_compound_request():
    window, choice = reviewer.search(QUERY + ", then book the second one", NOW, True)
    assert choice == "second"
    assert window["starts_at"] == "2031-05-10T12:00:00+05:30"
    assert window["ends_at"] == "2031-05-10T17:00:00+05:30"
    assert window["member_ids"] == list(reviewer.DEMO.values())
    assert reviewer.search(QUERY + " and cancel everything", NOW, True) is None


def test_separate_second_choice_retains_guests():
    window, _ = reviewer.search(QUERY, NOW, True)
    slots = [
        {"starts_at": f"2031-05-10T{a}:00+05:30", "ends_at": f"2031-05-10T{b}:00+05:30"}
        for a, b in [("12:00", "12:45"), ("12:45", "13:30")]
    ]
    state = dialogue.update(
        {},
        QUERY,
        {"status": "completed", "result": {"slots": slots}, "search_window": window},
        NOW,
    )
    msg = "Please book the second one."
    resolved = dialogue.resolve(msg, state, NOW)
    plan = explicit.bind(
        resolved, {"check_availability": {}, "book_appointment": {}}, NOW
    )
    assert plan["arguments"] == dict(
        slots[1], member_ids=window["member_ids"], title="Team meeting"
    )
    assert dialogue.resolve(msg, state, NOW + timedelta(minutes=15)) == msg


def test_polite_followups_preserve_active_target():
    state = {
        "active": {
            "id": reviewer.DEMO["priya"],
            "starts_at": NOW.isoformat(),
            "ends_at": (NOW + timedelta(minutes=45)).isoformat(),
            "cancelled": False,
        },
        "expires_at": (NOW + timedelta(minutes=15)).isoformat(),
    }
    assert dialogue.resolve(
        "Actually, shift it to Friday at 4 pm.", state, NOW
    ).endswith("4 PM for 45 minutes")
    assert (
        dialogue.resolve("Could you call it off?", state, NOW)
        == "cancel " + state["active"]["id"]
    )
