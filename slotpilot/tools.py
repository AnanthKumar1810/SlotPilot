"""Flat MCP tool signatures over the same operations and models as the REST API."""

from typing import Annotated
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field, StrictBool, StrictInt

from . import members, scheduling
from .availability import availability
from .schemas import Booking, Interval, Timestamp, Window

Key = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9._~-]{1,128}$",
        description="Use a fresh key for each action. Reuse it only to retry that action.",
    ),
]
Guests = Annotated[list[UUID], Field(max_length=50, default_factory=list)]
Duration = Annotated[StrictInt, Field(ge=1, le=1440)]
SlotLimit = Annotated[StrictInt, Field(ge=1, le=20)]
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
CREATE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)


def register(server: FastMCP, execute) -> None:
    """Bind tools to the transport's authenticated transaction runner."""

    @server.tool(annotations=CREATE)
    async def book_appointment(
        title: Annotated[str, Field(min_length=1, max_length=200)],
        starts_at: Timestamp,
        ends_at: Timestamp,
        member_ids: Guests,
        idempotency_key: Key | None = None,
    ) -> CallToolResult:
        """Reserve up to 24 hours for the organizer and distinct guests. Include UTC offsets."""
        body = Booking(
            title=title,
            starts_at=starts_at,
            ends_at=ends_at,
            member_ids=member_ids,
        )
        return await execute(
            scheduling.book, write=True, key=idempotency_key, **body.model_dump()
        )

    @server.tool(annotations=READ)
    async def get_appointment(appointment_id: UUID) -> CallToolResult:
        """Retrieve a meeting you organize or attend, including guest IDs and cancellation state."""
        return await execute(
            scheduling.get,
            invited=True,
            write=False,
            key=None,
            appointment_id=appointment_id,
        )

    @server.tool(annotations=READ)
    async def list_appointments(
        include_cancelled: StrictBool = False,
        limit: Annotated[StrictInt, Field(ge=1, le=100)] = 50,
        offset: Annotated[StrictInt, Field(ge=0, lt=2**63)] = 0,
    ) -> CallToolResult:
        """List meetings you organize or attend by start time, excluding cancelled meetings by default."""
        return await execute(
            members.list_appointments,
            invited=True,
            write=False,
            key=None,
            include_cancelled=include_cancelled,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=CHANGE)
    async def reschedule_appointment(
        appointment_id: UUID,
        starts_at: Timestamp,
        ends_at: Timestamp,
        idempotency_key: Key | None = None,
        expected_version: str | None = None,
    ) -> CallToolResult:
        """Move a meeting and all its guests to a new interval with explicit UTC offsets."""
        body = Interval(starts_at=starts_at, ends_at=ends_at)
        return await execute(
            scheduling.reschedule,
            write=True,
            key=idempotency_key,
            expected_version=expected_version,
            appointment_id=appointment_id,
            **body.model_dump(),
        )

    @server.tool(annotations=CHANGE)
    async def cancel_appointment(
        appointment_id: UUID,
        idempotency_key: Key | None = None,
        expected_version: str | None = None,
    ) -> CallToolResult:
        """Cancel a meeting you organize and release all reservations, preserving history."""
        return await execute(
            scheduling.cancel,
            write=True,
            key=idempotency_key,
            expected_version=expected_version,
            appointment_id=appointment_id,
        )

    @server.tool(annotations=CREATE)
    async def add_member(
        appointment_id: UUID,
        member_id: UUID,
        idempotency_key: Key | None = None,
        expected_version: str | None = None,
    ) -> CallToolResult:
        """Add one available guest to an active meeting you organize."""
        return await execute(
            members.add_member,
            write=True,
            key=idempotency_key,
            expected_version=expected_version,
            appointment_id=appointment_id,
            member_id=member_id,
        )

    @server.tool(annotations=CHANGE)
    async def remove_member(
        appointment_id: UUID,
        member_id: UUID,
        idempotency_key: Key | None = None,
        expected_version: str | None = None,
    ) -> CallToolResult:
        """Remove one guest as organizer or leave using your own member ID. The organizer cannot be removed."""
        return await execute(
            members.remove_member,
            write=True,
            key=idempotency_key,
            expected_version=expected_version,
            appointment_id=appointment_id,
            member_id=member_id,
        )

    async def check_availability(
        starts_at: Timestamp,
        ends_at: Timestamp,
        member_ids: Guests,
        duration_minutes: Duration = 30,
        limit: SlotLimit = 5,
    ) -> CallToolResult:
        """Check if the entire window is free for the organizer and guests. Maximum 31 days."""
        body = Window(
            starts_at=starts_at,
            ends_at=ends_at,
            member_ids=member_ids,
            duration_minutes=duration_minutes,
            limit=limit,
        )
        return await execute(availability, write=False, key=None, **body.model_dump())

    # Both views use one database snapshot and the same response as POST /availability.
    server.tool(annotations=READ)(check_availability)
    server.tool(
        name="suggest_slots",
        description=(
            "Find the earliest non-overlapping free slots of duration_minutes in a window "
            "of up to 31 days. Suggestions do not reserve time. Use book_appointment to commit."
        ),
        annotations=READ,
    )(check_availability)
