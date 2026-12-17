"""Local two-server exercise. Leaves one cancelled appointment in demo history."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def demo():
    headers = {"Authorization": "Bearer " + os.environ["API_TOKEN"]}
    key = uuid4().hex
    start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=7)
    body = {
        "title": "SlotPilot parity demo",
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(minutes=15)).isoformat(),
    }
    url = "http://127.0.0.1:8000/appointments"
    async with (
        httpx.AsyncClient(headers=headers, trust_env=False, timeout=10) as client,
        streamable_http_client("http://127.0.0.1:8001/mcp", http_client=client) as (
            read,
            write,
            _,
        ),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        print("Discovered", len((await session.list_tools()).tools), "tools")
        response = await client.post(url, json=body, headers={"Idempotency-Key": key})
        response.raise_for_status()
        saved = response.json()
        path = url + "/" + saved["id"]
        try:
            replay = await session.call_tool(
                "book_appointment", body | {"idempotency_key": key}
            )
            if replay.isError or replay.structuredContent != saved:
                raise RuntimeError("Replay differed from REST result")
            print("Verified shared booking", saved["id"])
            cancelled = await session.call_tool(
                "cancel_appointment", {"appointment_id": saved["id"]}
            )
            state = (await client.get(path)).raise_for_status().json()
            if (
                cancelled.isError
                or not state["cancelled"]
                or state != cancelled.structuredContent
            ):
                raise RuntimeError("Cancellation mismatch")
            print("Verified MCP cancellation over REST")
        finally:
            (await client.delete(path)).raise_for_status()


if __name__ == "__main__":
    asyncio.run(demo())
