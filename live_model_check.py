"""Exercise the configured model through a dedicated SlotPilot sandbox.

Set API_TOKEN, start the agent in model mode, and run python live_model_check.py.
Only use trusted servers and a synthetic reviewer account. Model mode and actual
tool effects are checked. Provider authenticity requires separate provider logs.
"""

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import UUID, uuid4

import httpx


class Failed(Exception):
    """A static explanation safe for a public test log."""


def require(condition, reason):
    if not condition:
        raise Failed(reason)


def endpoint(value):
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise argparse.ArgumentTypeError("Invalid URL") from None
    if (
        url.userinfo
        or url.query
        or url.fragment
        or not url.host
        or not (
            url.scheme == "https"
            or url.scheme == "http"
            and url.host in {"localhost", "127.0.0.1", "::1", "api", "agent"}
        )
    ):
        raise argparse.ArgumentTypeError("Use HTTPS or a local sandbox URL")
    return value.rstrip("/")


def check(client, api, agent, evidence):
    sid = None
    title = "SlotPilot check " + uuid4().hex[:12]
    start = (datetime.now(UTC) + timedelta(days=14)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    evidence["stage"] = "find_free_interval"
    for _ in range(7):
        end = start + timedelta(minutes=30)
        window = {
            "starts_at": start.isoformat(),
            "ends_at": end.isoformat(),
            "member_ids": [],
        }
        free = client.post(api + "/availability", json=window).raise_for_status().json()
        if free["available"] is True:
            break
        start += timedelta(days=1)
    else:
        raise Failed("Use a free demo calendar. Seven candidate slots are occupied.")
    collection = api + "/appointments"

    def chat(message, status, preview=None):
        nonlocal sid
        request_id = preview["request_id"] if preview else str(uuid4())
        body = {"message": message, "request_id": request_id}
        if sid:
            body["session_id"] = sid
        if preview:
            body["approval"] = preview["proposal"]
        answer = client.post(agent + "/agent/chat", json=body).raise_for_status().json()
        require(
            answer["planner"]
            in ({"approval"} if preview else {"model", "explicit_routed"}),
            "Expected model mode. Check agent configuration.",
        )
        require(answer["request_id"] == request_id, "Request ID mismatch")
        if not sid:
            sid = str(UUID(answer["session_id"]))
        require(answer["session_id"] == sid, "Session changed")
        evidence.setdefault("turns", []).append(
            {
                "status": answer["status"],
                "planner": answer["planner"],
                "trace": [
                    {
                        k: step[k]
                        for k in ("tool", "purpose", "outcome", "discovered")
                        if k in step
                    }
                    for step in answer["trace"]
                ],
            }
        )
        require(answer["status"] == status, f"Expected agent status {status}")
        return answer

    def traced(reply, tool):
        require(
            any(
                row.get("tool") == tool and row.get("outcome") == "ok"
                for row in reply["trace"]
            ),
            f"Missing successful tool call {tool}",
        )

    def matches(row):
        return (
            row["title"] == title
            and datetime.fromisoformat(row["starts_at"]) == start
            and datetime.fromisoformat(row["ends_at"]) == end
            and row.get("member_ids", []) == []
        )

    def active():
        rows = client.get(collection, params={"limit": 100}).raise_for_status().json()
        require(len(rows) < 100, "Use a small, isolated demo calendar")
        return [row for row in rows if matches(row)]

    evidence["stage"] = "model_read"
    read = chat("List my meetings", "completed")
    require(
        any(step.get("discovered", 0) >= 9 for step in read["trace"]),
        "Missing MCP discovery",
    )
    traced(read, "list_appointments")
    require(
        isinstance(read["result"]["appointments"], list), "Invalid appointment list"
    )

    evidence["stage"] = "booking_preview"
    require(not active(), "Unexpected title collision")
    command = f"Book a meeting titled '{title}' from {start.isoformat()} to {end.isoformat()}. No guests."
    evidence["cleanup"] = "pending"
    try:
        preview = chat(command, "confirm")
        action = preview["proposal"]
        proposed = action["arguments"]
        evidence["proposal_checks"] = {
            "tool": action["tool"] == "book_appointment",
            "title": proposed.get("title") == title,
            "start": bool(proposed.get("starts_at"))
            and datetime.fromisoformat(proposed["starts_at"]) == start,
            "end": bool(proposed.get("ends_at"))
            and datetime.fromisoformat(proposed["ends_at"]) == end,
            "guests": proposed.get("member_ids", []) == [],
        }
        require(
            action["tool"] == "book_appointment" and matches(action["arguments"]),
            "Refused a different meeting, time or participant list",
        )
        require(not active(), "Booking occurred before approval")

        evidence["stage"] = "booking_approval"
        booked = chat(command, "completed", preview)
        traced(booked, "book_appointment")
        traced(booked, "get_appointment")
        saved = booked["result"]
        require(active() == [saved], "REST did not show exactly one matching booking")
        uid = str(UUID(saved["id"]))
        path = collection + "/" + uid

        evidence["stage"] = "cancel_preview"
        preview = chat("Cancel it", "confirm")
        require(
            preview["proposal"]
            == {"tool": "cancel_appointment", "arguments": {"appointment_id": uid}},
            "Refused cancellation of an unexpected appointment",
        )
        require(
            client.get(path).raise_for_status().json() == saved,
            "Meeting changed before approval",
        )

        evidence["stage"] = "cancel_approval"
        cancelled = chat("Cancel it", "completed", preview)
        traced(cancelled, "cancel_appointment")
        traced(cancelled, "get_appointment")
        row = client.get(path).raise_for_status().json()
        require(
            row == cancelled["result"] and row["cancelled"],
            "REST cancellation mismatch",
        )
        audit = client.get(agent + "/agent/sessions/" + sid).raise_for_status().json()
        require(audit["total"] >= 5, "Missing persisted conversation turns")
        evidence["stage"] = "complete"
    finally:
        try:
            for event in active():
                path = collection + "/" + str(UUID(event["id"]))
                require(
                    matches(client.get(path).raise_for_status().json()),
                    "Record changed",
                )
                require(
                    client.delete(path).raise_for_status().json()["cancelled"],
                    "Cleanup failed",
                )
            evidence["cleanup"] = "verified" if not active() else "check_sandbox"
        except (httpx.HTTPError, Failed, KeyError, TypeError, ValueError):
            evidence["cleanup"] = "check_sandbox"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--api-url",
        type=endpoint,
        default=os.getenv("API_URL", "http://127.0.0.1:8000"),
    )
    parser.add_argument(
        "--agent-url",
        type=endpoint,
        default=os.getenv("AGENT_URL", "http://127.0.0.1:8002"),
    )
    args = parser.parse_args()
    token = os.getenv("API_TOKEN")
    if not token:
        parser.error("Set API_TOKEN for a dedicated demo organizer")
    evidence = {
        "started_utc": datetime.now(UTC).isoformat(),
        "stage": "connect",
        "cleanup": "not_needed",
    }
    started = monotonic()
    try:
        with httpx.Client(
            headers={"Authorization": "Bearer " + token},
            timeout=55,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            check(client, args.api_url, args.agent_url, evidence)
    except Failed as exc:
        evidence["failure"] = str(exc)
    except httpx.HTTPStatusError as exc:
        evidence["failure"] = f"HTTP {exc.response.status_code}"
    except Exception as exc:  # noqa: BLE001 - never print server data or credentials
        evidence["failure"] = type(exc).__name__
    evidence["elapsed_seconds"] = round(monotonic() - started, 3)
    evidence["passed"] = "failure" not in evidence and evidence["cleanup"] == "verified"
    print(json.dumps(evidence, indent=2))
    return int(not evidence["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
