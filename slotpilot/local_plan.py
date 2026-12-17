"""Offline, single-intent scheduling grammar. Never infer people or identifiers."""

import re
from datetime import date, datetime, timedelta
from uuid import UUID

_ID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
_WHEN = re.compile(
    r"(?P<action>.+) (?P<day>today|tomorrow|[0-9]{4}-[0-9]{2}-[0-9]{2}) "
    r"at (?P<hour>0?[1-9]|1[0-2])(?::(?P<minute>[0-5][0-9]))? ?(?P<period>am|pm) "
    r"for (?P<duration>[1-9][0-9]{0,3}) (?:min|minute)s?",
    re.IGNORECASE | re.ASCII,
)
_HELP = {
    "clarify": "Could you give one request, for example 'Book Design review tomorrow at 3 PM for 30 minutes', or include the appointment UUID for changes?"
}


def _window(match, now):
    day = match["day"].lower()
    if day in ("today", "tomorrow"):
        target = now.date() + timedelta(days=int(day == "tomorrow"))
    else:
        target = date.fromisoformat(day)
    hour = int(match["hour"]) % 12 + (12 if match["period"].lower() == "pm" else 0)
    start = datetime(
        target.year,
        target.month,
        target.day,
        hour,
        int(match["minute"] or 0),
        tzinfo=now.tzinfo,
    )
    duration = int(match["duration"])
    if duration > 1440 or start <= now:
        raise ValueError
    return start, duration


def local_plan(message: str, tools: dict, history: list[dict], now: datetime) -> dict:
    """Choose a single discovered tool, scoped to one request's history."""

    def call(name, **args):
        if name not in tools:
            return {
                "clarify": f"The {name} tool is unavailable. Could you try another scheduling action?"
            }
        return {"tool": name, "arguments": args}

    if len(message) > 2000:
        return _HELP
    text = " ".join(message.split()).removesuffix(".")
    normalized = text.lower()
    if normalized in ("list my meetings", "list my appointments"):
        return call("list_appointments")
    direct = re.fullmatch(
        rf"(get|cancel) (?:meeting |appointment )?({_ID})", normalized
    )
    if direct:
        return call(direct[1] + "_appointment", appointment_id=direct[2])
    for verb, link in (("add", "to"), ("remove", "from")):
        item = re.fullmatch(rf"{verb} (?:guest )?({_ID}) {link} ({_ID})", normalized)
        if item:
            return call(verb + "_member", member_id=item[1], appointment_id=item[2])
    match = _WHEN.fullmatch(text)
    if not match:
        return _HELP
    try:
        start, duration = _window(match, now)
        end = start + timedelta(minutes=duration)
        horizon = start + timedelta(days=1)
    except (ValueError, OverflowError):
        return {
            "clarify": "What valid future date, time and duration (1–1440 minutes) should I use?"
        }
    interval = {"starts_at": start.isoformat(), "ends_at": end.isoformat()}
    action = match["action"]
    move = re.fullmatch(rf"reschedule ({_ID})", action.lower())
    if move:
        return call("reschedule_appointment", appointment_id=move[1], **interval)
    parts = re.split(r" with ", action, flags=re.IGNORECASE)
    if len(parts) > 2:
        return _HELP
    guests = []
    if len(parts) == 2:
        raw = [v.strip().lower() for v in parts[1].split(",")]
        if (
            len(raw) > 50
            or len(raw) != len(set(raw))
            or not all(re.fullmatch(_ID, v) for v in raw)
        ):
            return {
                "clarify": "Which distinct guest UUIDs should I invite? Separate them with commas."
            }
        guests = [str(UUID(v)) for v in raw]
    window = {**interval, "member_ids": guests, "duration_minutes": duration}
    suggestions = {**window, "ends_at": horizon.isoformat(), "limit": 3}
    if parts[0].lower() == "check availability":
        return call("check_availability", **window)
    if parts[0].lower() == "suggest slots":
        return call("suggest_slots", **suggestions)
    book = re.fullmatch(r"book ([\w .&'-]{1,200})", parts[0], re.IGNORECASE)
    if not book or re.search(
        r"\b(?:cancel|reschedule|remove|add|book|with|tomorrow|today)\b",
        book[1],
        re.IGNORECASE,
    ):
        return _HELP
    if not history:
        return call("check_availability", **window)
    last = history[-1]
    if last["tool"] != "check_availability" or last["arguments"] != window:
        return _HELP
    available = last["result"].get("available")
    if available is True:
        return call("book_appointment", title=book[1], member_ids=guests, **interval)
    if available is False:
        return call("suggest_slots", **suggestions)
    return _HELP
