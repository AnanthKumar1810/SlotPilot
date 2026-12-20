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
    operations = sorted(tools) + ["clarify"]
    return {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": "Classify the user's scheduling intent. Return a JSON object with one key, tool. "
                "Use the requested operation, not a prerequisite. Scheduling a new meeting means book_appointment. "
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
