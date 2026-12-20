"""Protocol tests against a live MCP server and the same database as REST."""

from contextlib import asynccontextmanager

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

pytestmark = pytest.mark.anyio
EVENT = {
    "title": "Engineering review",
    "starts_at": "2035-01-01T15:30:00+05:30",
    "ends_at": "2035-01-01T16:30:00+05:30",
}
TOOLS = {
    "book_appointment",
    "get_appointment",
    "list_appointments",
    "reschedule_appointment",
    "cancel_appointment",
    "add_member",
    "remove_member",
    "check_availability",
    "suggest_slots",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@asynccontextmanager
async def connect(url, token):
    async with (
        httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=10
        ) as client,
        streamable_http_client(url, http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


async def invoke(session, name, **args):
    reply = await session.call_tool(name, args)
    assert not reply.isError, reply.content
    assert reply.structuredContent is not None
    return reply.structuredContent


async def test_discovery(interfaces):
    _, url, tokens, _ = interfaces
    async with connect(url, tokens[0]) as session:
        tools = (await session.list_tools()).tools
        assert {tool.name for tool in tools} == TOOLS
        for tool in tools:
            assert tool.description
            assert {"actor", "organizer_id", "token", "api_key"}.isdisjoint(
                tool.inputSchema["properties"]
            )


async def test_rest_and_mcp_lifecycle(interfaces):
    rest, url, tokens, users = interfaces
    async with connect(url, tokens[0]) as session:
        created = await invoke(session, "book_appointment", **EVENT)
        target = {"appointment_id": created["id"]}
        path = "/appointments/" + created["id"]
        assert rest.get(path).json() == created
        assert await invoke(session, "list_appointments") == {"appointments": [created]}
        guest = {"member_id": str(users[1])}
        invited = await invoke(session, "add_member", **target, **guest)
        assert invited["member_ids"] == [guest["member_id"]]
        assert invited == rest.get(path).json()
        moved = await invoke(
            session,
            "reschedule_appointment",
            **target,
            starts_at="2035-01-01T11:00:00Z",
            ends_at="2035-01-01T12:00:00Z",
        )
        assert moved == rest.get(path).json()
        assert moved["starts_at"] != created["starts_at"]
        removed = await invoke(session, "remove_member", **target, **guest)
        assert removed["member_ids"] == []
        assert removed == rest.get(path).json()
        cancelled = await invoke(session, "cancel_appointment", **target)
        assert cancelled["cancelled"] and cancelled == rest.get(path).json()
        assert await invoke(session, "get_appointment", **target) == cancelled


async def test_availability_and_booking_conflict(interfaces):
    rest, url, tokens, _ = interfaces
    assert rest.post("/appointments", json=EVENT).status_code == 201
    window = {
        "starts_at": "2035-01-01T10:00:00Z",
        "ends_at": "2035-01-01T12:00:00Z",
        "duration_minutes": 30,
        "limit": 2,
    }
    reference = rest.post("/availability", json=window).json()
    assert not reference["available"] and len(reference["slots"]) == 2
    async with connect(url, tokens[0]) as session:
        assert await invoke(session, "check_availability", **window) == reference
        assert (await invoke(session, "suggest_slots", **window))["slots"] == reference[
            "slots"
        ]
        conflict = await session.call_tool("book_appointment", EVENT)
        assert conflict.isError and conflict.structuredContent["status"] == 409
        assert len(rest.get("/appointments").json()) == 1


async def test_cross_transport_replay(interfaces):
    rest, url, tokens, _ = interfaces
    key = "network-retry"
    created = rest.post("/appointments", json=EVENT, headers={"Idempotency-Key": key})
    assert created.status_code == 201
    async with connect(url, tokens[0]) as session:
        assert (
            await invoke(
                session,
                "book_appointment",
                **(EVENT | {"starts_at": "2035-01-01T10:00:00Z"}),
                idempotency_key=key,
            )
            == created.json()
        )
        conflict = await session.call_tool(
            "book_appointment", EVENT | {"idempotency_key": key, "title": "Changed"}
        )
        assert conflict.isError and conflict.structuredContent["status"] == 409
        original = await invoke(
            session,
            "cancel_appointment",
            appointment_id=created.json()["id"],
            idempotency_key="cancel",
        )
        assert (
            rest.delete(
                "/appointments/" + created.json()["id"],
                headers={"Idempotency-Key": "cancel"},
            ).json()
            == original
        )
        assert len(rest.get("/appointments?include_cancelled=true").json()) == 1


async def test_organizer_isolation(interfaces):
    rest, url, tokens, _ = interfaces
    event = rest.post("/appointments", json=EVENT).json()
    async with connect(url, tokens[1]) as session:
        assert await invoke(session, "list_appointments") == {"appointments": []}
        for name in ["get_appointment", "cancel_appointment"]:
            reply = await session.call_tool(name, {"appointment_id": event["id"]})
            assert reply.isError and reply.structuredContent["status"] == 404
    assert rest.get("/appointments/" + event["id"]).json() == event


async def test_missing_and_invalid_credentials(interfaces):
    _, url, _, _ = interfaces
    async with httpx.AsyncClient(trust_env=False) as client:
        for headers in [{}, {"Authorization": "Bearer invalid"}]:
            response = await client.post(
                url,
                headers=headers,
                json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
            )
            assert response.status_code == 401


async def test_invalid_input_has_no_side_effects(interfaces):
    rest, url, tokens, users = interfaces
    async with connect(url, tokens[0]) as session:
        for changes in [
            {"starts_at": "2035-01-01T10:00:00"},
            {"member_ids": [str(users[0])]},
            {"organizer_id": str(users[1])},
            {"actor": str(users[1])},
            {"member_ids": None},
        ]:
            assert (
                await session.call_tool("book_appointment", EVENT | changes)
            ).isError
        assert rest.get("/appointments").json() == []


async def test_rotation_and_duplicate_headers(interfaces, dsn):
    from uuid import uuid4

    import psycopg

    from slotpilot.access import provision

    _, url, tokens, users = interfaces
    fresh = uuid4().hex
    async with httpx.AsyncClient(trust_env=False) as client:
        with psycopg.connect(dsn) as conn:
            provision(conn, users[0], fresh)
        for keys in [[tokens[0]], [fresh, tokens[1]]]:
            response = await client.post(
                url, headers=[("Authorization", f"Bearer {k}") for k in keys], json={}
            )
            assert response.status_code == 401
    async with connect(url, fresh) as session:
        assert await invoke(session, "list_appointments") == {"appointments": []}


async def test_strict_duration(interfaces):
    _, url, tokens, _ = interfaces
    async with connect(url, tokens[0]) as session:
        result = await session.call_tool(
            "check_availability",
            {
                "starts_at": EVENT["starts_at"],
                "ends_at": EVENT["ends_at"],
                "duration_minutes": True,
            },
        )
        assert result.isError and result.structuredContent["status"] == 422


async def test_concurrent_identities(interfaces):
    import asyncio

    _, url, tokens, users = interfaces

    async def book(i):
        async with connect(url, tokens[i]) as session:
            created = await invoke(
                session, "book_appointment", **EVENT, idempotency_key="shared"
            )
            assert created["organizer_id"] == str(users[i])
            assert (await invoke(session, "list_appointments"))["appointments"] == [
                created
            ]

    await asyncio.gather(book(0), book(1))


async def test_both_reject_implicit_epoch(interfaces):
    rest, url, tokens, _ = interfaces
    async with connect(url, tokens[0]) as session:
        for value in [1700000000, "1700000000"]:
            body = EVENT | {"starts_at": value}
            assert rest.post("/appointments", json=body).status_code == 422
            assert (await session.call_tool("book_appointment", body)).isError
        assert rest.get("/appointments").json() == []


async def test_guest_calendar_and_departure(interfaces):
    rest, url, tokens, users = interfaces
    guest = str(users[1])
    event = rest.post("/appointments", json=EVENT | {"member_ids": [guest]}).json()
    target = {"appointment_id": event["id"]}
    async with connect(url, tokens[1]) as session:
        assert await invoke(session, "get_appointment", **target) == event
        assert (await invoke(session, "list_appointments"))["appointments"] == [event]
        for name, args in [
            ("cancel_appointment", {}),
            ("reschedule_appointment", {k: EVENT[k] for k in ("starts_at", "ends_at")}),
        ]:
            result = await session.call_tool(name, target | args)
            assert result.isError and result.structuredContent["status"] == 404
        assert (await invoke(session, "remove_member", member_id=guest, **target))[
            "member_ids"
        ] == []
        assert (await session.call_tool("get_appointment", target)).isError
        assert (await invoke(session, "book_appointment", **EVENT))[
            "organizer_id"
        ] == guest
