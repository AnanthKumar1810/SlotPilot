"""Optional isolated REST/MCP demo. The agent and public-schema reports stay out."""

import hashlib
import hmac
import os
import re
from uuid import UUID

KEY = "SLOTPILOT_REVIEW_SHA256"
OWNER = UUID("00000000-0000-0000-0000-000000000001")


def authenticate(conn, token):
    digest = os.getenv(KEY, "")
    if not digest or not token.startswith("sp_review_") or len(token) > 128:
        return False
    if not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), digest):
        return False
    return bool(
        conn.execute(
            """SELECT 1 FROM sp_review.lease
           WHERE digest=%s AND expires_at > clock_timestamp()""",
            (digest,),
        ).fetchone()
    )


def select_calendar(conn):
    # Transaction-local only. Do not fall back to public on missing tables.
    conn.execute("SET LOCAL search_path TO sp_review")
    if not conn.execute(
        "SELECT 1 FROM sp_review.lease WHERE digest=%s AND expires_at > clock_timestamp()",
        (os.environ[KEY],),
    ).fetchone():
        raise ValueError("Reviewer access expired")


def initialize():
    digest = os.getenv(KEY)
    if not digest:
        return
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Expected a SHA-256 digest for the reviewer")
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, make_url, text
    from sqlalchemy.pool import NullPool

    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql+psycopg")
    with create_engine(url, poolclass=NullPool).begin() as conn:
        conn.exec_driver_sql("SELECT pg_advisory_xact_lock(7092154502)")
        conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS sp_review")
        conn.exec_driver_sql("SET LOCAL search_path TO sp_review")
        cfg = Config("alembic.ini")
        cfg.attributes["review_connection"] = conn
        command.upgrade(cfg, "head")
        conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS sp_review.lease (
            digest text PRIMARY KEY, expires_at timestamptz NOT NULL)""")
        # Restarts and rollbacks cannot renew the same credential.
        conn.execute(
            text("""INSERT INTO sp_review.lease VALUES
            (:digest, clock_timestamp() + interval '72 hours') ON CONFLICT DO NOTHING"""),
            {"digest": digest},
        )
        for n, name in enumerate(("organizer", "rahul", "priya"), 1):
            conn.execute(
                text("""INSERT INTO sp_review.users(id,email,timezone)
                VALUES (:id,:email,'Asia/Kolkata') ON CONFLICT (id) DO NOTHING"""),
                {"id": UUID(int=n), "email": f"{name}@example.org"},
            )
