"""Scheduling operations shared by the HTTP and MCP adapters.

Pass a psycopg connection with dict_row. A write uses a savepoint inside
the caller's transaction so a failed reservation never leaves a partial event.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TypedDict
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import ExclusionViolation, ForeignKeyViolation


class AppointmentRow(TypedDict):
    id: UUID
    organizer_id: UUID
    title: str
    starts_at: datetime
    ends_at: datetime
    cancelled: bool
    member_ids: list[UUID]


class NotFound(Exception):
    """Appointment is absent or belongs to another organizer."""


class Conflict(Exception):
    """A participant is unavailable or the event is already cancelled."""


def _interval(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("Include a UTC offset on both timestamps")
    try:
        start, end = start.astimezone(UTC), end.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("Time outside supported UTC range") from exc
    if end <= start:
        raise ValueError("End must be after start")
    return start, end


def _appointment_interval(starts_at: datetime, ends_at: datetime) -> tuple[datetime, datetime]:
    start, end = _interval(starts_at, ends_at)
    if end - start > timedelta(days=1):
        raise ValueError("Appointment duration exceeds 24 hours")
    return start, end


@contextmanager
def _write(conn: Connection[dict]):
    try:
        with conn.transaction():
            yield
    except ExclusionViolation as exc:
        if exc.diag.constraint_name != "no_overlapping_reservations":
            raise
        raise Conflict("Participant unavailable") from exc
    except ForeignKeyViolation as exc:
        if exc.diag.constraint_name not in {
            "appointments_organizer_id_fkey",
            "reservations_user_id_fkey",
        }:
            raise
        raise ValueError("Unknown participant") from exc


def get(
    conn: Connection[dict], actor: UUID, appointment_id: UUID, *, invited: bool = False
) -> AppointmentRow:
    row = conn.execute(
        """
        SELECT a.id, a.organizer_id, a.title, a.starts_at, a.ends_at, a.cancelled, ARRAY(
            SELECT user_id FROM reservations
            WHERE appointment_id = a.id AND user_id <> a.organizer_id
            ORDER BY user_id
        ) AS member_ids
        FROM appointments AS a WHERE a.id = %s AND (a.organizer_id = %s OR
        (%s AND EXISTS (SELECT 1 FROM reservations r WHERE r.appointment_id=a.id AND r.user_id=%s)))
        """,
        (appointment_id, actor, invited, actor),
    ).fetchone()
    if row is None:
        raise NotFound("Appointment not found")
    return AppointmentRow(**row)


def book(
    conn: Connection[dict],
    actor: UUID,
    title: str,
    starts_at: datetime,
    ends_at: datetime,
    member_ids: list[UUID],
) -> AppointmentRow:
    if len(member_ids) > 50 or "\x00" in title:
        raise ValueError("Maximum 50 guests and no NUL characters in titles")
    title = title.strip()
    if not title or len(title) > 200:
        raise ValueError("Title must contain 1 to 200 characters")
    start, end = _appointment_interval(starts_at, ends_at)
    if actor in member_ids or len(set(member_ids)) != len(member_ids):
        raise ValueError("Participants must be distinct, including the organizer")
    appointment_id = uuid4()
    with _write(conn):
        # Serialize overlapping sets before inserting into the exclusion index.
        conn.execute(
            "SELECT id FROM users WHERE id=ANY(%s) ORDER BY id FOR NO KEY UPDATE",
            ([actor, *member_ids],),
        ).fetchall()
        conn.execute(
            """INSERT INTO appointments (id, organizer_id, title, starts_at, ends_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (appointment_id, actor, title, start, end),
        )
        # Take reservations in a stable order when multiple people overlap.
        conn.execute(
            """INSERT INTO reservations (appointment_id, user_id, starts_at, ends_at, cancelled)
               SELECT %s, member, %s, %s, FALSE
               FROM unnest(%s::uuid[]) AS members(member) ORDER BY member""",
            (appointment_id, start, end, [actor, *member_ids]),
        )
        return get(conn, actor, appointment_id)


def reschedule(
    conn: Connection[dict],
    actor: UUID,
    appointment_id: UUID,
    starts_at: datetime,
    ends_at: datetime,
) -> AppointmentRow:
    start, end = _appointment_interval(starts_at, ends_at)
    with _write(conn):
        row = conn.execute(
            """SELECT starts_at, ends_at, cancelled FROM appointments
               WHERE id=%s AND organizer_id=%s FOR UPDATE""",
            (appointment_id, actor),
        ).fetchone()
        if not row:
            raise NotFound("Appointment not found")
        if row["cancelled"]:
            raise Conflict("Cannot reschedule a cancelled appointment")
        if (row["starts_at"], row["ends_at"]) == (start, end):
            raise Conflict("Appointment is already at this time")
        conn.execute(
            """SELECT u.id FROM users u JOIN reservations r ON r.user_id=u.id
            WHERE r.appointment_id=%s ORDER BY u.id FOR NO KEY UPDATE OF u""",
            (appointment_id,),
        ).fetchall()
        # The composite FK cascades this change to every reservation.
        result = conn.execute(
            """UPDATE appointments SET starts_at = %s, ends_at = %s
               WHERE id = %s AND organizer_id = %s AND NOT cancelled""",
            (start, end, appointment_id, actor),
        )
        if not result.rowcount:
            raise Conflict("Cannot reschedule a cancelled appointment")
        return get(conn, actor, appointment_id)


def cancel(conn: Connection[dict], actor: UUID, appointment_id: UUID) -> AppointmentRow:
    """Repeated cancellations return the existing cancelled appointment."""
    with _write(conn):
        conn.execute(
            """UPDATE appointments SET cancelled = TRUE
               WHERE id = %s AND organizer_id = %s AND NOT cancelled""",
            (appointment_id, actor),
        )
        return get(conn, actor, appointment_id)
