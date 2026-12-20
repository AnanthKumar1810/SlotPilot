"""An isolated reviewer must never fall through to the public calendar."""

import hashlib
from uuid import uuid4

import psycopg

from slotpilot import review_access


def test_expiry_and_calendar_boundary(dsn, interfaces, monkeypatch):
    rest, _, _, _ = interfaces
    token = "sp_review_" + uuid4().hex
    digest = hashlib.sha256(token.encode()).hexdigest()
    monkeypatch.setenv(review_access.KEY, digest)
    review_access.initialize()
    headers = {"Authorization": "Bearer " + token}
    event = dict(
        title="Test", starts_at="2036-01-01T10:00:00Z", ends_at="2036-01-01T11:00:00Z"
    )
    row = rest.post("/appointments", headers=headers, json=event)
    assert row.status_code == 201
    path = "/appointments/" + row.json()["id"]
    assert rest.get(path).status_code == 404
    assert rest.get(path, headers=headers).status_code == 200
    assert rest.get("/reports/upcoming", headers=headers).status_code == 403
    assert rest.delete(path, headers=headers).status_code == 200
    with psycopg.connect(dsn) as db:
        db.execute(
            "UPDATE sp_review.lease SET expires_at=now() WHERE digest=%s", (digest,)
        )
    review_access.initialize()
    assert rest.get(path, headers=headers).status_code == 401
