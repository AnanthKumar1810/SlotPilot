"""Run locally as a database administrator to issue or rotate a user key."""

import os
import secrets
import sys
from uuid import UUID

import psycopg

from .access import provision

if __name__ == "__main__":
    token = secrets.token_urlsafe(32)
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        provision(conn, UUID(sys.argv[1]), token)
    print(token)
