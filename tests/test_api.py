from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from slotpilot.api import app

payload = {
    "title": "Design",
    "starts_at": "2035-05-01T15:30:00+05:30",
    "ends_at": "2035-05-01T16:30:00+05:30",
}


@pytest.fixture
def client(dsn, committed):
    token = uuid4().hex
    import psycopg

    from slotpilot.access import provision

    with psycopg.connect(dsn) as db:
        provision(db, committed[0], token)
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as session:
        yield session


def test_probes_and_auth(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    client.headers.clear()
    assert client.post("/appointments", json=payload).status_code == 401
    assert (
        client.get(
            f"/appointments/{uuid4()}", headers={"Authorization": "Bearer bad"}
        ).status_code
        == 401
    )


def test_lifecycle(client, committed):
    data = dict(payload, member_ids=[str(committed[1])])
    created = client.post("/appointments", json=data)
    assert created.status_code == 201
    path = "/appointments/" + created.json()["id"]
    assert client.get(path).json() == created.json()
    assert client.post("/appointments", json=payload).status_code == 409
    assert (
        client.patch(
            path,
            json={
                "starts_at": "2035-05-02T10:00:00Z",
                "ends_at": "2035-05-02T11:00:00Z",
            },
        ).status_code
        == 200
    )
    assert client.post("/appointments", json=data).status_code == 201
    assert client.delete(path).json()["cancelled"]
    assert client.get(path).json()["cancelled"]


def test_errors(client):
    for change in [
        {"title": " "},
        {"title": "a\0b"},
        {"organizer_id": str(uuid4())},
        {"member_ids": [str(uuid4())]},
        {"starts_at": "2035-05-01T10:00:00"},
    ]:
        assert client.post("/appointments", json=payload | change).status_code == 422
    assert client.get(f"/appointments/{uuid4()}").status_code == 404


def test_utc_underflow(client):
    assert (
        client.post(
            "/appointments", json=payload | {"starts_at": "0001-01-01T00:00:00+01:00"}
        ).status_code
        == 422
    )
