"""Organizer-scoped appointment listing and guest management."""

from uuid import UUID

from .scheduling import Conflict, NotFound, _write, get


def _lock_appointment(conn, actor: UUID, appointment_id: UUID, member_id: UUID) -> dict:
    # Serialize guest changes with cancellation and rescheduling. Load guests in
    # a separate statement after waiting for any previous transaction to commit.
    row = conn.execute(
        """SELECT starts_at, ends_at, cancelled FROM appointments
           WHERE id = %s AND organizer_id = %s FOR UPDATE""",
        (appointment_id, actor),
    ).fetchone()
    if row is None:
        raise NotFound("Appointment not found")
    if row["cancelled"]:
        raise Conflict("Cannot change a cancelled appointment")
    if member_id == actor:
        raise ValueError("The organizer cannot be added or removed as a guest")
    return row


def add_member(conn, actor: UUID, appointment_id: UUID, member_id: UUID) -> dict:
    with _write(conn):
        event = _lock_appointment(conn, actor, appointment_id, member_id)
        guests = get(conn, actor, appointment_id)["member_ids"]
        if member_id in guests:
            raise Conflict("Guest is already a member")
        if len(guests) >= 50:
            raise Conflict("Appointment already has 50 guests")
        # Match book()'s per-user locking before checking the exclusion index.
        if not conn.execute(
            "SELECT id FROM users WHERE id = %s FOR NO KEY UPDATE", (member_id,)
        ).fetchone():
            raise ValueError("Unknown participant")
        conn.execute(
            """INSERT INTO reservations (appointment_id, user_id, starts_at, ends_at)
               VALUES (%s, %s, %s, %s)""",
            (appointment_id, member_id, event["starts_at"], event["ends_at"]),
        )
        return get(conn, actor, appointment_id)


def remove_member(conn, actor: UUID, appointment_id: UUID, member_id: UUID) -> dict:
    with _write(conn):
        if actor == member_id:
            row = conn.execute(
                """SELECT organizer_id,cancelled FROM appointments a
                WHERE id=%s AND EXISTS (SELECT 1 FROM reservations r WHERE r.appointment_id=a.id AND r.user_id=%s)
                FOR UPDATE OF a""",
                (appointment_id, actor),
            ).fetchone()
            if not row:
                raise NotFound("Appointment not found")
            if row["organizer_id"] == actor:
                raise ValueError("The organizer cannot leave")
            if row["cancelled"]:
                raise Conflict("Cannot leave a cancelled appointment")
            actor = row["organizer_id"]
        else:
            _lock_appointment(conn, actor, appointment_id, member_id)
        removed = conn.execute(
            "DELETE FROM reservations WHERE appointment_id = %s AND user_id = %s",
            (appointment_id, member_id),
        )
        if not removed.rowcount:
            raise NotFound("Guest not found")
        return get(conn, actor, appointment_id)


def list_appointments(
    conn,
    actor: UUID,
    include_cancelled: bool = False,
    limit: int = 50,
    offset: int = 0,
    *,
    invited=False,
) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError("Offset must be a nonnegative signed bigint")
    if type(include_cancelled) is not bool:
        raise ValueError("include_cancelled must be boolean")
    return conn.execute(
        """SELECT a.*, ARRAY(
               SELECT user_id FROM reservations
               WHERE appointment_id = a.id AND user_id <> a.organizer_id
               ORDER BY user_id
           ) AS member_ids
           FROM appointments AS a
           WHERE (a.organizer_id = %s OR (%s AND EXISTS
           (SELECT 1 FROM reservations r WHERE r.appointment_id=a.id AND r.user_id=%s))) AND (%s OR NOT a.cancelled)
           ORDER BY a.starts_at, a.id LIMIT %s OFFSET %s""",
        (actor, invited, actor, include_cancelled, limit, offset),
    ).fetchall()
