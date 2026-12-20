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
