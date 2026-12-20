"""Short-lived PostgreSQL calendars. No organizer IDs or bearer tokens stored."""

import asyncio
import os

import psycopg
from psycopg.types.json import Jsonb

connections = asyncio.Semaphore(4)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS public.reviewer_calendars (
        id uuid PRIMARY KEY,
        expires_at timestamptz NOT NULL,
        events jsonb NOT NULL CHECK (jsonb_typeof(events) = 'array')
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS public.slotpilot_memory (
        owner text PRIMARY KEY, version bigint NOT NULL DEFAULT 1,
        expires_at timestamptz NOT NULL, state jsonb NOT NULL
    )""")
    db.execute("DELETE FROM public.slotpilot_memory WHERE expires_at <= now()")
    db.execute("DELETE FROM public.reviewer_calendars WHERE expires_at <= now()")


async def query(sql, *params):
    async with (
        connections,
        await psycopg.AsyncConnection.connect(
            os.environ["DATABASE_URL"],
            connect_timeout=4,
            options="-c statement_timeout=4000",
        ) as db,
    ):
        cursor = await db.execute(sql, params)
        if cursor.description:
            row = await cursor.fetchone()
            if row is None:
                raise psycopg.OperationalError("Calendar expired or changed")
            return row[0]


async def create(uid, events, ttl):
    await query(
        """INSERT INTO public.reviewer_calendars VALUES
        (%s, now() + %s * interval '1 second', %s)""",
        uid,
        ttl,
        Jsonb(events),
    )


async def read(uid):
    return await query(
        """SELECT events FROM public.reviewer_calendars
        WHERE id = %s AND expires_at > now()""",
        uid,
    )


async def save(uid, previous, events):
    return await query(
        """UPDATE public.reviewer_calendars SET events = %s
        WHERE id = %s AND expires_at > now() AND events = %s RETURNING events""",
        Jsonb(events),
        uid,
        Jsonb(previous),
    )


async def prune():
    await query("DELETE FROM public.slotpilot_memory WHERE expires_at <= now()")
    await query("DELETE FROM public.reviewer_calendars WHERE expires_at <= now()")
