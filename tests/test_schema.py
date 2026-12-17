"""Verify invariants even for writes that bypass the API."""

from uuid import uuid4

import pytest
from psycopg import errors


def user(conn):
    return conn.execute(
        "INSERT INTO users(email) VALUES (%s) RETURNING id",
        (f"{uuid4()}@example.org",),
    ).fetchone()["id"]


def reserve(conn, uid, start=9, end=10):
    row = conn.execute(
        """INSERT INTO appointments(organizer_id, title, starts_at, ends_at)
           VALUES (%s, 'Test', %s, %s) RETURNING id""",
        (uid, f"2030-01-01 {start:02}:00Z", f"2030-01-01 {end:02}:00Z"),
    ).fetchone()
    conn.execute(
        """INSERT INTO reservations(appointment_id, user_id, starts_at, ends_at)
           SELECT id, organizer_id, starts_at, ends_at FROM appointments WHERE id=%s""",
        (row["id"],),
    )
    return row["id"]


def test_positive_duration(conn):
    with pytest.raises(errors.CheckViolation), conn.transaction():
        reserve(conn, user(conn), 9, 9)


def test_range_boundaries_and_cancellation(conn):
    uid = user(conn)
    first = reserve(conn, uid)
    reserve(conn, uid, 10, 11)
    reserve(conn, user(conn))
    with pytest.raises(errors.ExclusionViolation), conn.transaction():
        reserve(conn, uid, 8, 10)
    conn.execute("UPDATE appointments SET cancelled=true WHERE id=%s", (first,))
    reserve(conn, uid)


def test_failed_reschedule_rolls_back(conn):
    uid = user(conn)
    first = reserve(conn, uid)
    reserve(conn, uid, 10, 11)
    with pytest.raises(errors.ExclusionViolation), conn.transaction():
        conn.execute(
            "UPDATE appointments SET ends_at=ends_at + interval '1 hour' WHERE id=%s",
            (first,),
        )
    assert conn.execute(
        "SELECT ends_at='2030-01-01 10:00Z' AS unchanged FROM appointments WHERE id=%s",
        (first,),
    ).fetchone()["unchanged"]


def test_member_cannot_bypass_conflict_by_faking_cancelled_state(conn):
    first = reserve(conn, user(conn))
    with pytest.raises(errors.ForeignKeyViolation), conn.transaction():
        conn.execute(
            "UPDATE reservations SET cancelled=true WHERE appointment_id=%s", (first,)
        )


def test_cannot_remove_organizer_reservation(conn):
    key = reserve(conn, user(conn))
    with pytest.raises(errors.ForeignKeyViolation), conn.transaction():
        conn.execute("DELETE FROM reservations WHERE appointment_id=%s", (key,))
        conn.execute("SET CONSTRAINTS organizer_reserved IMMEDIATE")
