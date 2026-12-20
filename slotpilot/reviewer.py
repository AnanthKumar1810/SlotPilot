"""Explicitly scoped directory and bounded slot selection for the seeded demo."""

import re
from datetime import timedelta

from .local_plan import _ID

DEMO = {
    name: f"00000000-0000-0000-0000-00000000000{i}"
    for i, name in enumerate(("rahul", "priya"), 2)
}
FIND = re.compile(
    r"(?:find|show)(?: me)? (?:a )?([1-9]\d{0,2})[- ]minutes? slots? with (.+?) tomorrow (morning|afternoon)"
    r"(?:(?:,? then| and) book (?:the )?(first|second|third) (?:one|slot))?",
    re.IGNORECASE,
)
PERIOD = {"morning": (9, 12), "afternoon": (12, 17)}


TELUGU_FIND = re.compile(
    r"(?:రేపు|repu|reypu) (ఉదయం|udayam|మధ్యాహ్నం|madhyaa?h?nam) "
    r"([^ ]+?) ?(?:తో|tho|to) "
    r"(?:(ముప్పై|muppai|muppay|[1-9]\d{0,2}) (?:నిమిషాల|nimishala|nimshala|minutes?)|(?:అరగంట|ara ?gantha|ara ?ganta)) "
    r"(?:మీటింగ్|meeting|సమావేశం) (?:కోసం|kosam) (?:ఖాళీ|khaali|khali) "
    r"(?:సమయాలు|samayaalu|samayalu|slots) (?:చూపించు|చూపు|chupinchu|choopinchu|chupu)"
)


def search(message, now, demo):
    text = " ".join(message.lower().split()).rstrip(".?!")
    match = FIND.fullmatch(text)
    if match:
        duration, names, period, choice = match.groups()
    elif telugu := TELUGU_FIND.fullmatch(text):
        when, guest, minutes = telugu.groups()
        period = "morning" if when in {"ఉదయం", "udayam"} else "afternoon"
        names = {"రాహుల్": "rahul", "ప్రియ": "priya"}.get(guest, guest)
        duration = minutes if minutes and minutes.isdecimal() else "30"
        choice = None
    else:
        return None
    guests = re.split(r" *, *| and ", names)
    if demo:
        guests = [DEMO.get(g, g) for g in guests]
    if (
        not all(re.fullmatch(_ID, g) for g in guests)
        or len(set(guests)) != len(guests)
        or len(guests) > 50
    ):
        return {
            "clarify": "Provide distinct guest UUIDs. Unknown names cannot be resolved."
        }
    day = (now + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    start, end = PERIOD[period]
    return {
        "member_ids": guests,
        "duration_minutes": int(duration),
        "starts_at": day.replace(hour=start).isoformat(),
        "ends_at": day.replace(hour=end).isoformat(),
        "limit": 3,
    }, choice
