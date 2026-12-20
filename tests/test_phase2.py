from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from slotpilot.access import provision
from slotpilot.api import app

event = {
    "title": "Design",
    "starts_at": "2035-01-01T10:00:00Z",
    "ends_at": "2035-01-01T11:00:00Z",
}
path = "/appointments"


@pytest.fixture
def auth(dsn, committed):
    keys = [uuid4().hex for _ in committed]
    with psycopg.connect(dsn) as db:
        for uid, key in zip(committed, keys, strict=True):
            provision(db, uid, key)
    with TestClient(app) as client:
        yield client, [{"Authorization": f"Bearer {k}"} for k in keys]


def test_independent_owners_and_rotation(auth, committed, dsn):
    c, (a, b, _) = auth
    item = c.post(path, json=event, headers=a).json()
    assert c.get(path, headers=b).json() == []
    assert c.get(path + "/" + item["id"], headers=b).status_code == 404
    assert c.get(path, headers=a).json() == [item]
    new = uuid4().hex
    with psycopg.connect(dsn) as db:
        provision(db, committed[0], new)
    assert c.get(path, headers=a).status_code == 401
    assert c.get(path, headers={"Authorization": "Bearer " + new}).json() == [item]


def test_member_availability_and_release(auth, committed):
    c, (a, b, _) = auth
    guest = str(committed[1])
    root = path + "/" + c.post(path, json=event, headers=a).json()["id"]
    k = a | {"Idempotency-Key": "invite"}
    for _ in range(2):
        assert c.post(root + "/members", json={"member_id": guest}, headers=k).json()[
            "member_ids"
        ] == [guest]
    window = {
        "starts_at": event["starts_at"],
        "ends_at": "2035-01-01T12:00:00Z",
        "duration_minutes": 60,
    }
    result = c.post("/availability", json=window, headers=b).json()
    assert result == {
        "available": False,
        "slots": [{"starts_at": event["ends_at"], "ends_at": window["ends_at"]}],
    }
    target = root + "/members/" + guest
    assert c.delete(target, headers=b).status_code == 404
    assert c.delete(target, headers=k).status_code == 409
    assert c.delete(target, headers=a).json()["member_ids"] == []
    assert c.post("/availability", json=window, headers=b).json()["available"]
    assert c.post(path, json=event, headers=b).status_code == 201
    assert (
        c.post(root + "/members", json={"member_id": guest}, headers=a).status_code
        == 409
    )
    assert c.get(root, headers=a).json()["member_ids"] == []


def test_replay_and_scope(auth):
    c, (a, b, _) = auth
    key = {"Idempotency-Key": "test-key"}
    first = c.post(path, json=event, headers=a | key)
    assert first.status_code == 201
    assert c.post(path, json=event, headers=b | key).status_code == 201
    assert (
        c.post(path, json=event | {"title": "Changed"}, headers=a | key).status_code
        == 409
    )
    target = path + "/" + first.json()["id"]
    assert c.delete(target, headers=a).status_code == 200
    assert c.post(path, json=event, headers=a | key).json() == first.json()
    assert c.get(path, headers=a).json() == []
    assert c.get(path + "?include_cancelled=true", headers=a).json()[0]["cancelled"]


def test_failed_request_does_not_consume_key(auth):
    c, (a, _, _) = auth
    bad = event | {"member_ids": [str(uuid4())]}
    k = a | {"Idempotency-Key": "retry"}
    assert c.post(path, json=bad, headers=k).status_code == 422
    assert c.post(path, json=event, headers=k).status_code == 201
    assert (
        c.post(
            path, json=event, headers=a | {"Idempotency-Key": "invalid key"}
        ).status_code
        == 422
    )


def test_concurrent_retries(auth):
    c, (a, _, _) = auth
    gate = Barrier(10, timeout=10)

    def send(_):
        gate.wait()
        reply = c.post(path, json=event, headers=a | {"Idempotency-Key": "net-retry"})
        assert reply.status_code == 201
        return reply.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        replies = list(pool.map(send, range(10)))
    assert replies == [replies[0]] * 10
    assert c.get(path, headers=a).json() == [replies[0]]


def test_concurrent_move_and_invite(auth, committed):
    c, (a, b, _) = auth
    target = path + "/" + c.post(path, json=event, headers=a).json()["id"]
    gate = Barrier(2, timeout=10)

    def send(invite):
        gate.wait()
        if invite:
            return c.post(
                target + "/members", json={"member_id": str(committed[1])}, headers=a
            )
        return c.patch(
            target,
            json={"starts_at": event["ends_at"], "ends_at": "2035-01-01T12:00:00Z"},
            headers=a,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(r.status_code == 200 for r in list(pool.map(send, [True, False])))
    assert c.post(path, json=event, headers=b).status_code == 201
    assert (
        c.post(
            path,
            json=event
            | {"starts_at": event["ends_at"], "ends_at": "2035-01-01T12:00:00Z"},
            headers=b,
        ).status_code
        == 409
    )


def test_window_limits(auth):
    c, (a, _, _) = auth
    window = {"starts_at": event["starts_at"], "ends_at": event["ends_at"]}
    for field in ["duration_minutes", "limit"]:
        assert (
            c.post("/availability", headers=a, json=window | {field: True}).status_code
            == 422
        )
    over = {"ends_at": "2035-01-02T11:00:00Z"}
    assert c.post(path, headers=a, json=event | over).status_code == 422
    target = path + "/" + c.post(path, headers=a, json=event).json()["id"]
    assert c.patch(target, headers=a, json=window | over).status_code == 422


def test_guest_routes(auth, committed):
    c, (a, b, other) = auth
    row = c.post(
        path, headers=a, json=event | {"member_ids": [str(committed[1])]}
    ).json()
    root = path + "/" + row["id"]
    assert c.get(root, headers=b).json() == row
    assert c.get(path, headers=b).json() == [row]
    assert c.delete(root + "/members/me", headers=other).status_code == 404
    assert c.delete(root, headers=b).status_code == 404
    assert c.delete(root + "/members/me", headers=b).status_code == 200
    assert c.get(root, headers=b).status_code == 404
    assert c.post(path, headers=b, json=event).status_code == 201
    assert c.head("/ready").status_code == 200
