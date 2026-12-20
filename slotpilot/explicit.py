"""Bind literal fields for complete requests. The model independently selects the tool."""

import json
import re

from .local_plan import local_plan


def bind(message, tools, now):
    match = re.fullmatch(
        r"""(?:book|schedule|create) (?:a )?(?:meeting |appointment )?(?:titled )?(?P<quote>['"])(?P<title>[^'"\n]{1,200})(?P=quote) from (?P<start>\S+) to (?P<end>\S+)\. No guests\.?""",
        message.strip(),
        re.IGNORECASE,
    )
    if match and "book_appointment" in tools:
        return {
            "tool": "book_appointment",
            "arguments": {
                "title": match["title"],
                "starts_at": match["start"],
                "ends_at": match["end"],
                "member_ids": [],
            },
        }
    direct = local_plan(message, tools, [], now)
    if (
        direct.get("tool") == "check_availability"
        and message.lower().startswith("book ")
        and "book_appointment" in tools
    ):
        # Extract only the requested fields. Runtime still performs a real preflight.
        from .local_plan import _WHEN

        match = _WHEN.fullmatch(" ".join(message.split()).removesuffix("."))
        if match:
            args = direct["arguments"].copy()
            args.pop("duration_minutes")
            args["title"] = re.split(
                " with ", match["action"][5:], flags=re.IGNORECASE
            )[0]
            return {"tool": "book_appointment", "arguments": args}
    if direct.get("tool") in {
        "list_appointments",
        "get_appointment",
        "cancel_appointment",
        "add_member",
        "remove_member",
        "reschedule_appointment",
    }:
        return direct
    return None


def route_request(model, message, tools):
    # The classifier only needs to know that a target exists. Keep actual
    # identifiers local to the binding and authorization layer.
    message = re.sub(
        r"(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",
        "the specified appointment or person",
        message,
    )
    message = re.sub(
        r"(?i)^(cancel|get) (?:appointment |meeting )?the specified appointment or person$",
        r"\1 the specified appointment",
        message,
    )
    operations = sorted(tools) + ["clarify"]
    return {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": "Classify the user's scheduling intent. Return a JSON object with one key, tool. "
                "Use the requested operation, not a prerequisite. Scheduling a new meeting means book_appointment. "
                "Cancelling an existing meeting means cancel_appointment. Looking up one means get_appointment. "
                "Listing meetings means list_appointments. Moving a meeting means reschedule_appointment. "
                "Adding or removing a guest means add_member or remove_member respectively. "
                "Choose clarify for unclear or compound intent. Available labels: "
                + ", ".join(operations),
            },
            {"role": "user", "content": message},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "scheduling_intent",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"tool": {"type": "string", "enum": operations}},
                    "required": ["tool"],
                    "additionalProperties": False,
                },
            },
        },
    }


def agrees(response, bound):
    reply = response.json()["choices"][0]["message"]
    return not reply.get("tool_calls") and json.loads(reply["content"]) == {
        "tool": bound["tool"]
    }


def negated_write(text):
    return bool(
        re.search(
            r"\b(?:don't|do not|never|not to|shouldn't|mustn't|no need to) (?:cancel|delete|call off|move|shift|reschedule|invite|add|remove|book|schedule|create)\b",
            text.casefold().replace("’", "'"),
        )
    )


def direct_request(message, tools, history, now, context):
    """Clarify incomplete first turns and bind title edits to a single MCP page."""
    from .dialogue import DAYS, MOVE, _move
    from .local_plan import _ID

    text = " ".join(message.casefold().split()).rstrip(".?!")
    text = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", text)
    if negated_write(text):
        return {"clarify": "No changes made. What would you like to do instead?"}
    if not history and not any(
        context.get(k) for k in ("recent", "draft", "pending", "active")
    ):
        if re.fullmatch(
            r"(?:book|schedule|arrange|create)(?: (?:a |an )?(?:meeting|appointment|call))?"
            r"(?: with [a-z'-]+(?: and [a-z'-]+)*)?",
            text,
        ):
            return {"clarify": "Which date, time window and duration should I use?"}
        if re.fullmatch(
            r"(?:book|cancel|move|shift|reschedule) (?:it|that meeting|this meeting)"
            r"(?: to (?:the )?(?:first|second|third) (?:one|slot))?",
            text,
        ):
            return {"clarify": "Which meeting or available time do you mean?"}
    cancel = re.fullmatch(r"(?:cancel|delete|call off) (.+)", text)
    move = re.fullmatch(r"(?:move|shift|reschedule) (.+?) (?:to|for) (.+)", text)
    if not (move or cancel) or re.search(_ID, text):
        return None
    title = (cancel or move)[1].strip()
    if title.startswith(('"', "'")) and title[-1] == title[0]:
        title = title[1:-1].strip()
    if title in {"it", "this meeting", "that meeting"}:
        return None
    if move:
        timing = MOVE.fullmatch("move it to " + move[2])
        if not timing or (
            timing[1] not in (*DAYS, "today", "tomorrow")
            and not re.fullmatch(r"\d{4}-\d\d-\d\d", timing[1])
        ):
            return None
    if not history:
        if "list_appointments" not in tools:
            return None
        return {"tool": "list_appointments", "arguments": {"limit": 100}}
    page = history[-1]
    if page["tool"] != "list_appointments":
        return None
    rows = page["result"]["appointments"]
    opts = page["arguments"]
    matches = [
        row
        for row in rows
        if not row["cancelled"] and row["title"].strip().casefold() == title
    ]
    if opts.get("offset") or len(rows) >= opts.get("limit", 50) or len(matches) != 1:
        return {
            "clarify": "I need a unique active meeting. Which appointment ID should I use?"
        }
    row = matches[0]
    if cancel:
        return {
            "tool": "cancel_appointment",
            "arguments": {"appointment_id": row["id"]},
        }
    try:
        return local_plan(_move(timing, row, now), tools, [], now)
    except (ValueError, OverflowError):
        return {"clarify": "What date, time and duration should I use?"}
