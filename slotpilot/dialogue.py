"""Resolve one fresh, owner-scoped follow-up into an explicit planner request."""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .local_plan import _ID, _WHEN, local_plan

IST = ZoneInfo("Asia/Kolkata")
TTL = timedelta(minutes=15)
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
CHOICES = {"first": 0, "second": 1, "third": 2, "1": 0, "2": 1, "3": 2}
# Only a complete selection against a fresh offer can create a preview.
# Prisma sometimes transcribes రెండో as "rendu" before singular "slot".
TELUGU_CHOICES = (
    r"(?:మొదటిది|modatidi|(?:మొదటి|modati) {slot})",
    r"(?:రెండోది|rendodi|(?:రెండో|రెండవ|rendo|rendu|rendava) {slot})",
    r"(?:మూడోది|moododi|(?:మూడో|మూడవ|moodo|mudo|moodava) {slot})",
)
SLOT = r"(?:slot|స్లాట్)(?: (?:book|బుక్) (?:chey(?:y?[iu])?|చెయ్యి|చేయి|చేయు|చెయ్యు))?"
TELUGU_SELECTIONS = tuple(re.compile(term.format(slot=SLOT)) for term in TELUGU_CHOICES)
MOVE = re.compile(
    r"(?:move|reschedule) it (?:to )?([a-z]+|\d{4}-\d{2}-\d{2}) "
    r"at (\d{1,2}(?::\d\d)? ?[ap]m)(?: for ([1-9]\d{0,3}) (?:min|minute)s?)?"
)


def _time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Missing appointment timezone")
    return stamp.astimezone(IST)


def _select(pending, index, now):
    slot = pending["slots"][index]
    start, end = _time(slot["starts_at"]), _time(slot["ends_at"])
    minutes = pending["duration_minutes"]
    if (
        start <= now
        or start.second
        or start.microsecond
        or end - start != timedelta(minutes=minutes)
    ):
        raise ValueError("Slot is stale or cannot be represented exactly")
    # Re-enter the booking path. A suggestion never reserves the time.
    return f"{pending['action']} {start:%Y-%m-%d} at {start:%I:%M %p} for {minutes} minutes"


def _move(match, active, now):
    day, clock, minutes = match.groups()
    if day in DAYS:
        delta = (DAYS.index(day) - now.weekday()) % 7 or 7
        day = (now.date() + timedelta(days=delta)).isoformat()
    if not minutes:
        elapsed = _time(active["ends_at"]) - _time(active["starts_at"])
        count, remainder = divmod(elapsed, timedelta(minutes=1))
        if remainder or not 1 <= count <= 1440:
            raise ValueError("Supply an explicit duration")
        minutes = str(count)
    return f"Reschedule {active['id']} {day} at {clock.upper()} for {minutes} minutes"


def resolve(message: str, state: dict, now: datetime) -> str:
    """Never substitute context into a compound, ambiguous or expired request."""
    text = " ".join(message.lower().split()).removesuffix(".")
    text = re.sub(
        r"^(?:(?:actually|please|could you|can you)[, ]+)+", "", text.rstrip("?!")
    )
    text = re.sub(r"^(?:call it off|cancel that meeting)$", "cancel it", text)
    text = re.sub(r"^(?:push|shift) (?:that meeting|it) ", "move it ", text)
    if text in (
        "show my calendar",
        "show me my meetings",
        "what meetings do i have",
        "list my meetings",
    ):
        return "List my meetings"
    now = now.astimezone(IST)
    try:
        if _time(state["expires_at"]) <= now:
            return message
        choice = re.fullmatch(
            r"(?:book |choose |take )?(?:the )?(first|second|third|[123])(?: one| slot)?",
            text,
        )
        if choice:
            return _select(state["pending"], CHOICES[choice[1]], now)
        for index, selection in enumerate(TELUGU_SELECTIONS):
            if selection.fullmatch(text):
                return _select(state["pending"], index, now)
        active = state["active"]
        if active["cancelled"] or not re.fullmatch(_ID, active["id"]):
            return message
        if text in ("cancel it", "get it") or re.fullmatch(
            rf"(?:add {_ID} to|remove {_ID} from) it", text
        ):
            return text[:-2] + active["id"]
        move = MOVE.fullmatch(text)
        if move:
            return _move(move, active, now)
    except (KeyError, IndexError, ValueError, TypeError, OverflowError):
        return message
    return message


def update(state: dict, message: str, response: dict, now: datetime) -> dict:
    """Only verified appointments or the immediately preceding offer can be referenced."""
    if response.get("status") == "clarify" and response.get("awaiting_duration"):
        return {
            "awaiting_duration": response["awaiting_duration"],
            "expires_at": (now + TTL).isoformat(),
        }
    if response.get("status") == "confirm":
        if not response.get("proposal"):
            return dict(state)
        return {
            **state,
            "draft": {
                "proposal": response["proposal"],
                "target": response.get("target"),
            },
            "expires_at": (now + TTL).isoformat(),
        }
    if response.get("status") == "conflict" and response.get("requested"):
        args = response["requested"]
        title = args["title"]
        if not re.fullmatch(r"[\w .&'-]{1,200}", title) or " with " in title.lower():
            return {}
        guests = ", ".join(args.get("member_ids", []))
        action = "Book " + title + (" with " + guests if guests else "")
        duration = (_time(args["ends_at"]) - _time(args["starts_at"])) // timedelta(
            minutes=1
        )
        return {
            "pending": {
                "action": action,
                "member_ids": args.get("member_ids", []),
                "title": title,
                "duration_minutes": duration,
                "slots": response["result"]["slots"][:3],
            },
            "expires_at": (now + TTL).isoformat(),
        }
    if response.get("status") != "completed" or response.get("left"):
        return {}
    now = now.astimezone(IST)
    expiry = (now + TTL).isoformat()
    result = response.get("result") or {}
    if "appointments" in result and state.get("active", {}).get("organizer_id"):
        return {"active": state["active"], "expires_at": state["expires_at"]}
    if response.get("search_window") and result.get("slots"):
        window = response["search_window"]
        return {
            "pending": {
                "member_ids": window["member_ids"],
                "action": "Book Team meeting"
                + (
                    " with " + ", ".join(window["member_ids"])
                    if window["member_ids"]
                    else ""
                ),
                "duration_minutes": window["duration_minutes"],
                "slots": result["slots"][:3],
            },
            "expires_at": expiry,
        }
    if result.get("id") and result.get("cancelled") is False:
        return {"active": dict(result), "expires_at": expiry}
    text = " ".join(message.split()).removesuffix(".")
    match = _WHEN.fullmatch(text)
    if not (match and text.lower().startswith("book ") and result.get("slots")):
        return {}
    # Retain only a valid booking request, never a free-form title from a tool result.
    plan = local_plan(text, {"check_availability": {}}, [], now)
    if plan.get("tool") != "check_availability":
        return {}
    return {
        "pending": {
            "action": match["action"],
            "slots": result["slots"][:3],
            "duration_minutes": plan["arguments"]["duration_minutes"],
        },
        "expires_at": expiry,
    }
