"""A model-selected appointment needs explicit or unique, complete evidence."""

from uuid import uuid4

import pytest

from slotpilot.runtime import grounded


def resolves(message, title, *, duplicate=False, cancelled=False, **options):
    uid = str(uuid4())
    rows = [{"title": title, "id": uid, "cancelled": False}]
    if duplicate:
        rows.append(
            {"title": title.upper(), "id": str(uuid4()), "cancelled": cancelled}
        )
    page = {
        "tool": "list_appointments",
        "arguments": options,
        "result": {"appointments": rows},
    }
    return grounded(message, {"appointment_id": uid}, [page])


@pytest.mark.parametrize(
    "message,title",
    [
        ("Cancel my meeting", "a"),
        ("Cancel my meeting", "my meeting"),
        ("Cancel it", "it"),
        ("Cancel that.", "that."),
        ("Cancel Review Board", "Review"),
        ("Cancel Review and Ops", "Ops"),
        ("Cancel " + str(uuid4()), "Cancel"),
    ],
)
def test_vague_or_partial_titles_do_not_ground_a_target(message, title):
    assert not resolves(message, title)


def test_only_unique_active_title_on_a_complete_page_is_grounded():
    assert resolves("Cancel design review", "Design Review")
    assert resolves('Please cancel "Design Review"', "Design Review")
    assert resolves("Get Ops", "Ops", duplicate=True, cancelled=True)
    assert not resolves("Cancel Ops", "Ops", duplicate=True)
    assert not resolves("Cancel Ops", "Ops", limit=1)
    assert not resolves("Cancel Ops", "Ops", offset=1)


def test_explicit_ids_keep_guest_and_meeting_roles_separate():
    uid, guest = str(uuid4()), str(uuid4())
    args = {"appointment_id": uid, "member_id": guest}
    assert grounded(f"Add {guest} to {uid}", args, [])
    assert not grounded(f"Add {guest} to {uid} or {uuid4()}", args, [])
    assert not grounded(f"Add {guest} to it", args | {"appointment_id": guest}, [])
    assert grounded(f"Cancel {uid}", {"appointment_id": uid}, [])


@pytest.mark.parametrize(
    "msg",
    [
        "Can you cancel Design Review?",
        "Move Design Review to Friday at 4 PM",
        "Could you please call off Design Review?",
    ],
)
def test_title_edits(msg):
    assert resolves(msg, "Design Review")
    assert not resolves(msg, "Design Review", duplicate=True)
    assert not resolves(msg, "Design Review", limit=1)
    assert not resolves(msg, "Design Review", offset=2)
