"""External checks for a dedicated seeded demo. Never use real calendars."""

import asyncio
import os
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .verify import require


def client(token):
    u = httpx.URL(os.environ["BASE_URL"])
    require(
        u.host
        and u.path == "/"
        and not (u.query or u.fragment or u.userinfo)
        and (
            u.scheme == "https"
            or (u.scheme == "http" and u.host in ("localhost", "127.0.0.1"))
        ),
        "Use an HTTPS origin",
    )
    return httpx.AsyncClient(
        base_url=u,
        headers={"Authorization": "Bearer " + token},
        trust_env=False,
        timeout=55,
    )


@asynccontextmanager
async def connect(c):
    async with (
        streamable_http_client(str(c.base_url.join("/mcp")), http_client=c) as (
            r,
            w,
            _,
        ),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        require(len((await session.list_tools()).tools) == 9, "Discovery failed")
        yield session


async def isolation(a, b):
    start = (
        datetime.now(UTC) + timedelta(days=60, minutes=uuid4().int % 43200)
    ).replace(microsecond=0, second=0)
    interval = {
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(minutes=30)).isoformat(),
    }
    data = dict(interval, title="Isolation " + uuid4().hex, member_ids=[])
    (await b.get("/appointments")).raise_for_status()
    async with connect(a) as owner, connect(b) as other:
        booked = await owner.call_tool("book_appointment", data)
        require(not booked.isError, "Booking failed")
        uid = str(UUID(booked.structuredContent["id"]))
        path = "/appointments/" + uid
        try:
            before = (await a.get(path)).raise_for_status().json()
            require(
                (await a.post("/appointments", json=data)).status_code == 409,
                "Conflict missing",
            )
            for method, body in (("PATCH", interval), ("DELETE", None)):
                require(
                    (await b.request(method, path, json=body)).status_code
                    in (403, 404),
                    "REST ownership failed",
                )
            for name, args in (
                ("reschedule_appointment", interval),
                ("cancel_appointment", {}),
            ):
                result = await other.call_tool(name, dict(args, appointment_id=uid))
                require(
                    result.isError
                    and result.structuredContent.get("status") in (403, 404),
                    "MCP ownership failed",
                )
            require(
                (await a.get(path)).raise_for_status().json() == before,
                "Owner record changed",
            )
        finally:
            (await a.delete(path)).raise_for_status()
            require(
                (await a.get(path)).raise_for_status().json()["cancelled"],
                "Cleanup failed",
            )
    print("PASS MCP booking, REST conflict, two-user REST/MCP isolation and cleanup")


async def turn(c, message, sid=None, expected="completed"):
    payload = {"message": message, "request_id": str(uuid4())}
    if sid:
        payload["session_id"] = sid
    start = time.monotonic()
    reply = (await c.post("/agent/chat", json=payload)).raise_for_status().json()
    elapsed = time.monotonic() - start
    print(f"{message} -> {reply['status']} ({elapsed:.2f}s)")
    require(
        reply["status"] == expected
        and reply["planner"]
        in (
            {"deterministic"}
            if message.startswith("Find ")
            else {"model", "explicit_routed"}
        ),
        "Unexpected chat result or local mode",
    )
    if sid:
        require(reply["session_id"] == sid, "Session changed")
    return reply


async def main():
    async with (
        client(os.environ["API_TOKEN"]) as a,
        client(os.environ["SECOND_TOKEN"]) as b,
    ):
        require(
            os.environ["API_TOKEN"] != os.environ["SECOND_TOKEN"],
            "Use distinct demo accounts",
        )
        await isolation(a, b)
        first = await turn(a, "Could you show me my meetings?")
        sid = first["session_id"]
        require(
            (await b.get("/agent/sessions/" + sid)).status_code in (403, 404),
            "Private session exposed",
        )
        await turn(
            a, "Find a 45-minute slot with Rahul and Priya tomorrow afternoon", sid
        )
        await turn(
            a,
            "Find a 45-minute slot with Rahul and Alex tomorrow afternoon",
            sid,
            "clarify",
        )
        preview = await turn(
            a,
            "Find a 45-minute slot with Rahul and Priya tomorrow afternoon, then book the second one",
            sid,
            "confirm",
        )
        proposal = preview["proposal"]
        require(
            proposal["tool"] == "book_appointment"
            and proposal["arguments"]["starts_at"]
            == preview["result"]["slots"][1]["starts_at"],
            "Wrong proposal",
        )
        print(
            "No chat writes approved. Restart web on the dedicated host, then press Enter within 10 minutes."
        )
        input()
        history = (await a.get("/agent/sessions/" + sid)).raise_for_status().json()
        require(
            history["total"] == 4
            and history["turns"][-1]["response"]["proposal"] == proposal,
            "Lost history",
        )
        await turn(a, "Please show my calendar", sid)
        require(
            (await a.get("/agent/sessions/" + sid)).raise_for_status().json()["total"]
            == 5,
            "Lost follow-up",
        )
        print(
            "PASS persisted session and follow-up. Verify the restart independently in server logs."
        )


if __name__ == "__main__":
    asyncio.run(main())
