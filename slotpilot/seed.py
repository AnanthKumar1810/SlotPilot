"""Idempotent local fixtures for the local demo."""

import os

import psycopg

from .access import provision

if __name__ == "__main__":
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        for n, name in enumerate(["organizer", "rahul", "priya"], 1):
            conn.execute(
                """INSERT INTO users(id,email,timezone) VALUES (%s,%s,'Asia/Kolkata')
                ON CONFLICT (id) DO NOTHING""",
                (f"00000000-0000-0000-0000-00000000000{n}", f"{name}@example.org"),
            )
        provision(conn, "00000000-0000-0000-0000-000000000001", os.environ["API_TOKEN"])
