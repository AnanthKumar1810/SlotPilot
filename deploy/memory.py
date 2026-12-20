"""Opt-in browser-bound calendar snapshots. Never store raw credentials or audio."""

import hashlib
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from .guest_store import query

COOKIE = "__Host-slotpilot-memory"
DAYS = 30
FIELDS = (
    "events",
    "conversation",
    "draft",
    "slots",
    "pending",
    "active",
    "recent",
    "edit_options",
    "edit_minutes",
    "telugu",
    "last",
    "history",
    "preferences",
    "receipts",
)


def identity(request):
    value = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[\w-]{43}", value, re.ASCII):
        return ""
    return hashlib.sha256(value.encode()).hexdigest()


def snapshot(g):
    return {k: getattr(g, k) for k in FIELDS}


async def enroll(g):
    secret = secrets.token_urlsafe(32)
    owner = hashlib.sha256(secret.encode()).hexdigest()
    await query(
        """WITH retired AS (DELETE FROM public.reviewer_calendars WHERE id=%s)
        INSERT INTO public.slotpilot_memory (owner, state, expires_at)
                 VALUES (%s,%s,now()+interval '30 days')""",
        g.calendar_id,
        owner,
        Jsonb(snapshot(g)),
    )
    g.owner = owner
    g.version = 1
    return secret


async def restore(g, owner):
    row = await query(
        """SELECT (SELECT jsonb_build_object('version',version,'state',state)
                     FROM public.slotpilot_memory WHERE owner=%s AND expires_at>now())""",
        owner,
    )
    if not row:
        return False
    g.version = row["version"]
    g.owner = owner
    for k in FIELDS:
        if k in row["state"]:
            setattr(g, k, row["state"][k])
    return True


async def commit(g):
    # Calendar, history and approval consumption are one atomic revision.
    version = await query(
        """WITH updated AS (UPDATE public.slotpilot_memory
        SET state=%s,version=version+1 WHERE owner=%s AND version=%s AND expires_at>now()
        RETURNING version) SELECT max(version) FROM updated""",
        Jsonb(snapshot(g)),
        g.owner,
        g.version,
    )
    if not version:
        return False
    g.version = version
    return True


async def current(g):
    return await query(
        """SELECT EXISTS(SELECT 1 FROM public.slotpilot_memory
        WHERE owner=%s AND version=%s AND expires_at>now())""",
        g.owner,
        g.version,
    )


async def clear(g):
    return await query(
        """WITH removed AS (DELETE FROM public.slotpilot_memory
        WHERE owner=%s AND version=%s RETURNING owner) SELECT count(*) FROM removed""",
        g.owner,
        g.version,
    )


def remember(g, message, result, approved):
    item = {
        "user": "Approved" if approved else message,
        "reply": result["message"],
        "at": datetime.now().astimezone().isoformat(),
        "conversation": g.conversation,
    }
    if result.get("proposal"):
        item["meeting"] = result["proposal"]["arguments"]
    elif approved:
        item["meeting"] = result["result"]
        item["approved"] = True
    g.history = [*g.history, item][-100:]
    g.receipts = dict(list(g.receipts.items())[-150:])


def context(g, message):
    """Join distinct approvals to live events. Never use draft text as evidence."""
    words = set(re.findall(r"\w+", message.casefold())) - {
        "a",
        "it",
        "that",
        "with",
        "for",
        "the",
        "to",
        "meeting",
        "my",
        "and",
        "on",
        "at",
    }
    events = {e["id"]: e for e in g.events}
    selected = []
    lengths = Counter()
    seen = set()
    for i, item in enumerate(reversed(g.history)):
        if not item.get("approved"):
            continue
        uid = item.get("meeting", {}).get("id")
        if uid in seen or uid not in events:
            continue
        seen.add(uid)
        e = events[uid]
        delta = datetime.fromisoformat(e["ends_at"]) - datetime.fromisoformat(
            e["starts_at"]
        )
        lengths[int(delta.total_seconds() / 60)] += 1
        summary = " ".join([e["title"], *e.get("member_ids", [])])
        score = len(words.intersection(re.findall(r"\w+", summary.casefold())))
        if score:
            selected.append(
                (
                    score,
                    -i,
                    {
                        "summary": summary[:450],
                        "start": e["starts_at"],
                        "end": e["ends_at"],
                        "at": item["at"],
                    },
                )
            )
    return {
        "preferences": g.preferences,
        "frequent_lengths": lengths.most_common(3),
        "related": [x[2] for x in sorted(selected, reverse=True)[:3]],
    }


def past_move(g, message, now):
    """Resolve 'move yesterday’s meeting with X to Friday and include Y'."""
    m = re.fullmatch(
        r"(?:please )?(?:move|reschedule) yesterday(?:['’]s|s)? (?:meeting|call) with ([\w -]+?) to (monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?: and (?:include|add) ([\w -]+))?[.!]?",
        message.strip(),
        re.IGNORECASE,
    )
    if not m:
        return None
    person, weekday, addition = m.groups()
    yesterday = now.date() - timedelta(days=1)
    rows = [
        e
        for e in g.events
        if datetime.fromisoformat(e["starts_at"]).astimezone(now.tzinfo).date()
        == yesterday
        and person.casefold() in {n.casefold() for n in e.get("member_ids", [])}
    ]
    if len(rows) != 1:
        return "Which meeting from yesterday? Please give its title and start time."
    row = rows[0]
    start = datetime.fromisoformat(row["starts_at"]).astimezone(now.tzinfo)
    days = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    date = now.date() + timedelta(
        days=(days.index(weekday.lower()) - now.weekday()) % 7 or 7
    )
    members = list(row.get("member_ids", []))
    if addition and addition.casefold() not in {n.casefold() for n in members}:
        if len(members) >= 8 or len(addition) > 48 or " and " in addition.casefold():
            return "Please add one guest at a time, up to eight."
        members.append(addition.title())
    return (
        row["id"],
        members,
        {"action": "move", "date": date.isoformat(), "time": start.strftime("%H:%M")},
    )
