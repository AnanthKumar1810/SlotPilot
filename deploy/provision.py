"""One-time setup for a fresh, dedicated PostgreSQL cluster."""

import os
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql


def main():
    command.upgrade(Config("alembic.ini"), "head")
    grants = (
        Path("database/grants.sql")
        .read_text()
        .split("BEGIN;", 1)[1]
        .split("COMMIT;", 1)[0]
    )
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute(grants)
        for role in ("api", "agent", "reader"):
            login = "sp_" + role
            password = os.environ[role.upper() + "_PASSWORD"]
            if len(password) < 32 or not password.isalnum():
                raise ValueError(
                    "Generate separate alphanumeric passwords of at least 32 characters"
                )
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                    sql.Identifier(login),
                    sql.Literal(password),
                    sql.Identifier("slotpilot_" + role),
                )
            )
        conn.execute("ALTER ROLE sp_reader SET default_transaction_read_only=on")


if __name__ == "__main__":
    main()
