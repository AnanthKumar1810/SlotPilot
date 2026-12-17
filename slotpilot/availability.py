"""Read-only common free time for an organizer and guests."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from .scheduling import _interval


def availability(
    conn,
    actor: UUID,
    starts_at: datetime,
    ends_at: datetime,
    member_ids: list[UUID],
    duration_minutes: int = 30,
    limit: int = 5,
) -> dict:
    """Return a snapshot. Only booking establishes a reservation.

    The entire interval may be free even if the requested duration cannot fit.
    Times are half-open. Never return event IDs, identities, or titles.
    """
    if not all(isinstance(t, datetime) for t in (starts_at, ends_at)):
        raise ValueError("A start and end timestamp are required")
    start, end = _interval(starts_at, ends_at)
    if end - start > timedelta(days=31):
        raise ValueError("Availability window cannot exceed 31 days")
    if type(duration_minutes) is not int or not 1 <= duration_minutes <= 1440:
        raise ValueError("Duration must be 1 to 1440 minutes")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("Limit must be 1 to 20 slots")
    if not isinstance(member_ids, (list, tuple)) or len(member_ids) > 50:
        raise ValueError("Supply up to 50 guest IDs")
    participants = [actor, *member_ids]
    if not all(isinstance(uid, UUID) for uid in participants):
        raise ValueError("Participant IDs must be UUIDs")
    if len(set(participants)) != len(participants):
        raise ValueError("Participants must be distinct, including the organizer")

    # Subtract the union of all busy intervals in one consistent statement.
    # Clip results to the caller's window, including events spanning both ends.
    row = conn.execute(
        """
        WITH request AS (
            SELECT %s::uuid[] AS people, tstzrange(%s, %s, '[)') AS window_range
        )
        SELECT (SELECT count(*) FROM users WHERE id=ANY(people)) AS known,
               tstzmultirange(window_range) - COALESCE((
                   SELECT range_agg(tstzrange(starts_at, ends_at, '[)'))
                   FROM reservations
                   WHERE user_id=ANY(people) AND NOT cancelled
                     AND starts_at < upper(window_range)
                     AND ends_at > lower(window_range)
               ), '{}'::tstzmultirange) AS free
        FROM request
        """,
        (participants, start, end),
    ).fetchone()
    if row["known"] != len(participants):
        raise ValueError("Unknown participant")

    free = row["free"]
    available = len(free) == 1 and free[0].lower == start and free[0].upper == end
    step = timedelta(minutes=duration_minutes)
    slots = []
    for gap in free:
        cursor = gap.lower.astimezone(UTC)
        while gap.upper - cursor >= step:
            slots.append({"starts_at": cursor, "ends_at": cursor + step})
            if len(slots) == limit:
                return {"available": available, "slots": slots}
            cursor += step
    return {"available": available, "slots": slots}
