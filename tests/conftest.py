import os
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row


@pytest.fixture(scope="session")
def dsn():
    url = os.environ["DATABASE_URL"]
    if not psycopg.conninfo.conninfo_to_dict(url).get("dbname", "").endswith("_test"):
        pytest.fail("Use a dedicated database ending in _test")
    return url


@pytest.fixture
def conn(dsn):
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        db.execute("SELECT 1")
        try:
            yield db
        finally:
            db.rollback()


@pytest.fixture
def users(conn):
    return [
        conn.execute(
            "INSERT INTO users(email) VALUES (%s) RETURNING id",
            (f"{uuid4()}@example.org",),
        ).fetchone()["id"]
        for _ in range(3)
    ]


@pytest.fixture
def committed(dsn):
    ids = [uuid4() for _ in range(3)]
    with psycopg.connect(dsn) as db:
        for uid in ids:
            db.execute(
                "INSERT INTO users(id,email) VALUES (%s,%s)",
                (uid, f"{uid}@example.org"),
            )
    try:
        yield ids
    finally:
        with psycopg.connect(dsn) as db:
            db.execute("DELETE FROM appointments WHERE organizer_id=ANY(%s)", (ids,))
            db.execute("DELETE FROM users WHERE id=ANY(%s)", (ids,))
