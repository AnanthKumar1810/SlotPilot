"""Black-box acceptance checks for an isolated, seeded SlotPilot demo stack."""

import argparse
import asyncio
import json
import os
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

RAHUL, PRIYA = str(UUID(int=2)), str(UUID(int=3))
MEETINGS = "/appointments"
TOOLS = {
    "book_appointment",
    "get_appointment",
    "cancel_appointment",
    "list_appointments",
    "reschedule_appointment",
    "add_member",
    "remove_member",
    "check_availability",
    "suggest_slots",
}


class CheckFailed(Exception):
    """Only code-owned, non-sensitive diagnostics may go in the report."""


def require(condition, reason="Unexpected result"):
    if not condition:
        raise CheckFailed(reason)


class Suite:
    def __init__(self, args, client):
        self.api = args.api_url.rstrip("/")
        self.agent = args.agent_url.rstrip("/")
        self.mcp = args.mcp_url
        self.client = client
        self.run_id = uuid4().hex
        self.title = "E2E " + self.run_id
        self.owned = set()
        self.rows = []
        self.cleanup_failures = 0
        self.base = (
            datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=14)
        ).replace(hour=9, minute=0, second=0, microsecond=0)

    @contextmanager
    def case(self, name):
        start = perf_counter()
        row = {"name": name, "passed": False}
        self.rows.append(row)
        try:
            yield
            row["passed"] = True
        except CheckFailed as exc:
            row["reason"] = str(exc)
            raise
        finally:
            row["elapsed_ms"] = round((perf_counter() - start) * 1000, 2)

    def remember(self, result):
        if isinstance(result, dict) and result.get("title") == self.title:
            self.owned.add(str(UUID(result["id"])))

    async def rest(self, method, path, expected=200, **kwargs):
        reply = await self.client.request(method, self.api + path, **kwargs)
        if reply.status_code == 201:
            self.remember(reply.json())
        require(
            reply.status_code == expected,
            f"Expected HTTP {expected}, got {reply.status_code}",
        )
        return reply.json()

    def slot(self, minutes, length=30):
        start = self.base + timedelta(minutes=minutes)
        return {
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(minutes=length)).isoformat(),
        }

    async def chat(self, message, **kwargs):
        reply = await self.client.post(
            self.agent + "/agent/chat",
            json={"message": message, "request_id": str(uuid4()), **kwargs},
        )
        require(reply.status_code == 200, f"Chat HTTP {reply.status_code}")
        data = reply.json()
        self.remember(data.get("result"))
        require(
            data["planner"] == "local", "Run with the offline planner on a seeded demo"
        )
        return data

    async def invalid_requests(self):
        body = {"title": self.title, **self.slot(0)}
        with self.case("REST rejects invalid credentials"):
            await self.rest(
                "GET", MEETINGS, 401, headers={"Authorization": "Bearer invalid"}
            )
        with self.case("REST rejects unknown meeting IDs"):
            await self.rest("GET", f"{MEETINGS}/{uuid4()}", 404)
        for label, patch in [
            ("blank title", {"title": " "}),
            (
                "missing offset",
                {"starts_at": self.base.replace(tzinfo=None).isoformat()},
            ),
            ("numeric epoch", {"starts_at": 1700000000}),
            ("zero duration", self.slot(0, 0)),
            ("negative duration", self.slot(0, -1)),
            ("overlong meeting", self.slot(0, 1441)),
            ("duplicate guests", {"member_ids": [RAHUL, RAHUL]}),
            ("unknown guest", {"member_ids": [str(uuid4())]}),
            ("forged organizer", {"organizer_id": PRIYA}),
        ]:
            with self.case("REST rejects " + label):
                await self.rest("POST", MEETINGS, 422, json=body | patch)
        with self.case("Availability rejects boolean duration"):
            await self.rest(
                "POST",
                "/availability",
                422,
                json=self.slot(0) | {"duration_minutes": True},
            )
        with self.case("Availability rejects windows over 31 days"):
            await self.rest("POST", "/availability", 422, json=self.slot(0, 32 * 1440))

    async def protocol(self, session):
        async def call(tool, error=None, **arguments):
            reply = await session.call_tool(tool, arguments)
            result = reply.structuredContent
            if tool == "book_appointment":
                self.remember(result)
            if error:
                require(
                    reply.isError and result["status"] == error,
                    f"Expected MCP tool error {error}",
                )
            else:
                require(not reply.isError and result is not None, "MCP tool failed")
            return result

        with self.case("Discover all nine scheduling tools"):
            tools = await session.list_tools()
            require(TOOLS.issubset({t.name for t in tools.tools}))
        body = {"title": self.title, **self.slot(0), "member_ids": [RAHUL]}
        key = self.run_id + "-create"
        with self.case("REST booking reserves guest and organizer"):
            created = await self.rest(
                "POST", MEETINGS, 201, json=body, headers={"Idempotency-Key": key}
            )
            uid = created["id"]
            require(
                uid in self.owned
                and created["member_ids"] == [RAHUL]
                and not created["cancelled"]
            )
        path = MEETINGS + "/" + uid
        target = {"appointment_id": uid}
        with self.case("MCP read equals REST booking"):
            require(await call("get_appointment", **target) == created)
        with self.case("MCP replays a REST write with equivalent UTC timestamps"):
            utc = {
                k: datetime.fromisoformat(v).astimezone(UTC).isoformat()
                for k, v in self.slot(0).items()
            }
            require(
                await call("book_appointment", idempotency_key=key, **(body | utc))
                == created
            )
        with self.case("Changed payload conflicts on reused key"):
            await call(
                "book_appointment", 409, idempotency_key=key, **(body | self.slot(120))
            )
        with self.case("Overlapping appointment conflicts on fresh request"):
            await self.rest("POST", MEETINGS, 409, json=body | self.slot(15))
        with self.case("Adjacent booking starts at prior end"):
            adjacent = await call("book_appointment", **(body | self.slot(30)))
            require(
                adjacent["id"] in self.owned
                and adjacent["starts_at"] == created["ends_at"]
            )
        with self.case("Failed move preserves original meeting"):
            await call("reschedule_appointment", 409, **target, **self.slot(30))
            require(await self.rest("GET", path) == created)
        with self.case("MCP guest addition visible through REST"):
            changed = await call("add_member", **target, member_id=PRIYA)
            require(
                set(changed["member_ids"]) == {RAHUL, PRIYA}
                and await self.rest("GET", path) == changed
            )
        with self.case("Duplicate guest rejected"):
            await self.rest("POST", path + "/members", 409, json={"member_id": PRIYA})
        with self.case("MCP removal releases guest"):
            changed = await call("remove_member", **target, member_id=PRIYA)
            require(
                changed["member_ids"] == [RAHUL]
                and await self.rest("GET", path) == changed
            )
        with self.case("MCP move visible through REST"):
            moved = await call("reschedule_appointment", **target, **self.slot(60))
            require(
                moved["starts_at"] == adjacent["ends_at"]
                and await self.rest("GET", path) == moved
            )
        with self.case("Availability returns only free subintervals"):
            window = self.slot(0, 120) | {"member_ids": [RAHUL]}
            free = await self.rest("POST", "/availability", json=window)
            require(not free["available"] and len(free["slots"]) == 2)
            require(
                [datetime.fromisoformat(s["starts_at"]) for s in free["slots"]]
                == [self.base, self.base + timedelta(minutes=90)]
            )
            require(await call("check_availability", **window) == free)
        with self.case("Slot suggestion parity"):
            require(await call("suggest_slots", **window) == free)
        with self.case("MCP list and REST list agree"):
            items = await self.rest("GET", MEETINGS)
            require(
                items == (await call("list_appointments"))["appointments"]
                and moved in items
            )
        with self.case("MCP cancellation replays through REST"):
            key = self.run_id + "-cancel"
            cancelled = await call("cancel_appointment", **target, idempotency_key=key)
            require(
                cancelled["cancelled"]
                and await self.rest("DELETE", path, headers={"Idempotency-Key": key})
                == cancelled
            )
        with self.case("Cancelled meeting rejects rescheduling"):
            await self.rest("PATCH", path, 409, json=self.slot(120))
        with self.case("Cancelled slot is bookable"):
            replacement = await self.rest(
                "POST", MEETINGS, 201, json=body | self.slot(60)
            )
            require(replacement["id"] != uid and replacement["id"] in self.owned)

    async def race(self):
        async def attempt():
            response = await self.client.post(
                self.api + MEETINGS, json={"title": self.title, **self.slot(150)}
            )
            if response.status_code == 201:
                self.remember(response.json())
            return response.status_code

        with self.case("Ten simultaneous requests yield one winner"):
            codes = await asyncio.gather(
                *(attempt() for _ in range(10)), return_exceptions=True
            )
            require(
                codes.count(201) == 1 and codes.count(409) == 9,
                "Expected one 201 and nine 409s",
            )

    async def conversation(self):
        with self.case("Ambiguous cancellation asks for clarification"):
            require((await self.chat("Cancel it"))["status"] == "clarify")
        command = f"Book {self.title} {self.base.date()} at 3 PM for 30 minutes"
        with self.case("Agent discovers, checks, books and verifies"):
            reply = await self.chat(command)
            uid = reply["result"]["id"]
            require(uid in self.owned and reply["status"] == "completed")
            require(
                {"check_availability", "book_appointment", "get_appointment"}.issubset(
                    {s.get("tool") for s in reply["trace"]}
                )
            )
            require(await self.rest("GET", MEETINGS + "/" + uid) == reply["result"])
        with self.case("Same request ID replays the booking"):
            replay = await self.chat(
                command, request_id=reply["request_id"], session_id=reply["session_id"]
            )
            require(replay["result"] == reply["result"])
        with self.case("Occupied slot yields alternatives"):
            conflict = await self.chat(command)
            slots = conflict["result"]["slots"]
            require(len(slots) >= 2 and not conflict["result"]["available"])
        with self.case("Second option uses persisted session"):
            second = await self.chat("second one", session_id=conflict["session_id"])
            selected = second["result"]
            require(selected["id"] in self.owned and selected["id"] != uid)
            require(
                selected["starts_at"] == slots[1]["starts_at"]
                and selected["ends_at"] == slots[1]["ends_at"]
            )
        with self.case("Cancel it affects only the selected meeting"):
            answer = await self.chat("Cancel it", session_id=conflict["session_id"])
            require(
                answer["result"]["id"] == selected["id"]
                and answer["result"]["cancelled"]
            )
            require(not (await self.rest("GET", MEETINGS + "/" + uid))["cancelled"])

    async def run(self):
        with self.case("REST readiness"):
            require((await self.rest("GET", "/ready"))["status"] == "ready")
        with self.case("Seeded participants share a free demo window"):
            for _ in range(10):
                free = await self.rest(
                    "POST",
                    "/availability",
                    json=self.slot(0, 1440) | {"member_ids": [RAHUL, PRIYA]},
                )
                if free["available"]:
                    break
                self.base += timedelta(days=1)
            require(free["available"], "No available demo day")
        await self.invalid_requests()
        async with (
            streamable_http_client(self.mcp, http_client=self.client) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await self.protocol(session)
        await self.race()
        await self.conversation()

    async def cleanup(self):
        for uid in sorted(self.owned):
            try:
                path = MEETINGS + "/" + uid
                row = await self.rest("GET", path)
                require(row["title"] == self.title and row["id"] == uid)
                if not row["cancelled"]:
                    require((await self.rest("DELETE", path))["cancelled"])
            except (httpx.HTTPError, CheckFailed, ValueError, KeyError, TypeError):
                self.cleanup_failures += 1


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--mcp-url", default="http://127.0.0.1:8001/mcp")
    parser.add_argument("--agent-url", default="http://127.0.0.1:8002")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    token = os.environ.get("API_TOKEN")
    if not token:
        parser.error("Set API_TOKEN to the seeded organizer key")
    for endpoint in (args.api_url, args.mcp_url, args.agent_url):
        url = httpx.URL(endpoint)
        if (
            url.userinfo
            or url.query
            or url.fragment
            or not url.host
            or not (
                url.scheme == "https"
                or url.scheme == "http"
                and url.host in {"localhost", "127.0.0.1", "::1", "api", "mcp", "agent"}
            )
        ):
            parser.error("Use clean HTTPS URLs or local demo endpoints")
    started = datetime.now(UTC)
    failure = None
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token},
        trust_env=False,
        timeout=55,
        follow_redirects=False,
    ) as client:
        suite = Suite(args, client)
        try:
            await suite.run()
        except Exception as exc:  # noqa: BLE001 - never print upstream messages or request headers
            failure = type(exc).__name__
        finally:
            await suite.cleanup()
    result = {
        "started_utc": started.isoformat(),
        "run_id": suite.run_id,
        "planner": "local",
        "passed": sum(row["passed"] for row in suite.rows),
        "attempted": len(suite.rows),
        "failure": failure,
        "cleanup_failures": suite.cleanup_failures,
        "checks": suite.rows,
    }
    report = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    print(report, end="")
    return int(bool(failure or suite.cleanup_failures))


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
