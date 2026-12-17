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


@pytest.fixture
def interfaces(dsn, committed):
    import socket
    import threading
    import time

    import uvicorn
    from fastapi.testclient import TestClient

    from slotpilot.access import provision
    from slotpilot.api import app
    from slotpilot.mcp_server import create_app

    tokens = [uuid4().hex for _ in committed]
    with psycopg.connect(dsn) as db:
        for user, token in zip(committed, tokens, strict=True):
            provision(db, user, token)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(create_app(), log_level="error", ws="none")
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(500):
                if server.started:
                    break
                if not thread.is_alive():
                    break
                time.sleep(0.01)
            assert server.started
            with TestClient(
                app, headers={"Authorization": "Bearer " + tokens[0]}
            ) as rest:
                yield rest, f"http://127.0.0.1:{port}/mcp", tokens, committed
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()
