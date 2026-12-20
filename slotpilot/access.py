"""One random API key per organizer. Rotation replaces the previous digest."""

import hashlib
import json
import re
from datetime import UTC, datetime
from uuid import UUID

from psycopg.types.json import Jsonb

from .scheduling import Conflict, NotFound, get
from .schemas import Appointment


def provision(conn, user_id, token):
    # Render-generated secrets are 32 random bytes in padded standard Base64.
    if not re.fullmatch(r"[A-Za-z0-9._~-]{32,256}|[A-Za-z0-9+/]{43}=", token):
        raise ValueError(
            "Use a random URL-safe token of 32 to 256 characters or a Base64-encoded 32-byte secret"
        )
    conn.execute(
        """INSERT INTO api_keys(user_id,digest) VALUES (%s,%s)
        ON CONFLICT(user_id) DO UPDATE SET digest=excluded.digest""",
        (user_id, hashlib.sha256(token.encode()).digest()),
    )


def identify(conn, token):
    if not token or len(token) > 256:
        return None
    row = conn.execute(
        "SELECT user_id FROM api_keys WHERE digest=%s",
        (hashlib.sha256(token.encode()).digest(),),
    ).fetchone()
    return row["user_id"] if row else None


def encode(value):
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError("Missing timestamp offset")
        try:
            return value.astimezone(UTC).isoformat()
        except OverflowError as exc:
            raise ValueError("Time outside supported UTC range") from exc
    if isinstance(value, UUID):
        return str(value)
    raise TypeError("Unsupported receipt value")


def version(record):
    snapshot = Appointment.model_validate(record).model_dump(mode="json")
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def _apply(conn, actor, operation, params):
    expected = params.pop("expected_version", None)
    if expected is None:
        return operation(conn, actor, **params)
    with conn.transaction():
        uid = params["appointment_id"]
        from .members import remove_member

        leaving = operation is remove_member and params.get("member_id") == actor
        if not conn.execute(
            """SELECT id FROM appointments a WHERE id=%s AND (organizer_id=%s OR
            (%s AND EXISTS(SELECT 1 FROM reservations r WHERE r.appointment_id=a.id AND r.user_id=%s))) FOR UPDATE OF a""",
            (uid, actor, leaving, actor),
        ).fetchone():
            raise NotFound("Appointment not found")
        if version(get(conn, actor, uid, invited=leaving)) != expected:
            raise Conflict("The appointment has changed since review")
        return operation(conn, actor, **params)


def mutate(conn, actor, key, operation, **params):
    """A successful write and its replay snapshot share one transaction."""
    if params.get("expected_version") is None:
        params.pop("expected_version", None)
    if key is None:
        return _apply(conn, actor, operation, params)
    if not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", key):
        raise ValueError("Invalid Idempotency-Key")
    request = json.dumps([operation.__name__, params], default=encode, sort_keys=True)
    fingerprint = hashlib.sha256(request.encode()).digest()
    with conn.transaction():
        # Lock only competing retries. Hash collisions merely serialize other keys.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"{actor}:{key}",)
        )
        old = conn.execute(
            "SELECT fingerprint,result FROM receipts WHERE actor=%s AND key=%s",
            (actor, key),
        ).fetchone()
        if old:
            if old["fingerprint"] != fingerprint:
                raise Conflict("Idempotency key already used for another request")
            return old["result"]
        result = _apply(conn, actor, operation, params)
        snapshot = json.loads(json.dumps(result, default=encode))
        conn.execute(
            "INSERT INTO receipts(actor,key,fingerprint,result) VALUES (%s,%s,%s,%s)",
            (actor, key, fingerprint, Jsonb(snapshot)),
        )
        return snapshot
