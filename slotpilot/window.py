"""Incomplete booking windows and edits to verified offers in model mode."""

import re
from datetime import datetime, timedelta

from . import explicit, reviewer
from .local_plan import _WHEN


def incomplete(message, now, directory):
    text = " ".join(message.casefold().split()).rstrip(".?!")
    match = re.fullmatch(
        r"([\w'-]+) (?:tho|to) (?:repu|tomorrow) (morning|afternoon) "
        r"(?:meeting|call) (?:schedule|book) (?:cheyyi|cheyi)",
        text,
    ) or re.fullmatch(
        r"(?:book|schedule) (?:a )?(?:meeting|call) with ([\w'-]+) tomorrow (morning|afternoon)",
        text,
    )
    if not match:
        return None
    guest = directory.get(match[1])
    if not guest:
        return {"clarify": "Who should attend? Provide the guest UUID and duration."}
    start, end = reviewer.PERIOD[match[2]]
    day = (now + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    return {
        "member_ids": [guest],
        "starts_at": day.replace(hour=start).isoformat(),
        "ends_at": day.replace(hour=end).isoformat(),
    }


def duration(text):
    if text in {"half an hour", "half hour"}:
        return 30
    if text in {"an hour", "one hour"}:
        return 60
    match = re.fullmatch(r"([1-9]\d{0,3}) (min(?:ute)?s?|hours?)", text)
    if match:
        minutes = int(match[1]) * (60 if match[2].startswith("hour") else 1)
        if minutes <= 1440:
            return minutes


def followup(message, context, tools, now):
    text = " ".join(message.split()).rstrip(".?!")
    waiting = context.get("awaiting_duration")
    if waiting:
        parts = re.split(r"[.,] +| and ", text.casefold(), maxsplit=1)
        minutes = duration(parts[0])
        if minutes:
            guests = list(waiting["member_ids"])
            if len(parts) == 2:
                extra = re.fullmatch(
                    r"([\w'-]+) ni (?:kuda )?add (?:cheyyi|cheyi)", parts[1]
                ) or re.fullmatch(r"(?:also )?add ([\w'-]+)", parts[1])
                guest = extra and context.get("directory", {}).get(extra[1])
                if not guest or guest in guests:
                    return {"clarify": "Please provide a distinct, known guest."}
                guests.append(guest)
            return {
                "tool": "suggest_slots",
                "arguments": waiting
                | {"member_ids": guests, "duration_minutes": minutes, "limit": 3},
            }
        return {"clarify": "Please specify the duration and guests again."}

    draft = context.get("draft", {}).get("proposal", {})
    if draft.get("tool") == "book_appointment":
        edit = re.fullmatch(r"(?:actually,? )?make it (.+)", text.casefold())
        if edit:
            minutes = duration(edit[1])
            if not minutes:
                return {"clarify": "What duration should I use?"}
            args = draft["arguments"]
            start = datetime.fromisoformat(args["starts_at"])
            return {
                "tool": "book_appointment",
                "arguments": args
                | {"ends_at": (start + timedelta(minutes=minutes)).isoformat()},
            }

    pending = context.get("pending", {})
    if pending.get("slots"):
        # dialogue.resolve expands an ordinal to a complete command.
        bound = explicit.bind(message, tools, now) if _WHEN.fullmatch(text) else None
        if bound and bound["tool"] == "book_appointment":
            args = bound["arguments"]
            if args["member_ids"] == pending.get("member_ids", []) and any(
                all(
                    datetime.fromisoformat(args[k]) == datetime.fromisoformat(slot[k])
                    for k in ("starts_at", "ends_at")
                )
                for slot in pending["slots"]
            ):
                return bound
        rename = re.fullmatch(
            r"(?:yes|yeah|ok|avunu),? call it ([\w .&'-]{1,200})", text, re.IGNORECASE
        )
        if rename and pending.get("title"):
            slot = pending["slots"][0]
            if datetime.fromisoformat(slot["starts_at"]) > now:
                return {
                    "tool": "book_appointment",
                    "arguments": {
                        "title": rename[1],
                        "member_ids": pending["member_ids"],
                        "starts_at": slot["starts_at"],
                        "ends_at": slot["ends_at"],
                    },
                }
