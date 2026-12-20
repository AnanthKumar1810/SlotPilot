"""Use the same libpq URL as the runtime without logging credentials."""

import os

from alembic import context
from sqlalchemy import create_engine, make_url
from sqlalchemy.pool import NullPool

url = make_url(os.environ["DATABASE_URL"])
if url.get_backend_name() != "postgresql":
    raise ValueError("SlotPilot requires PostgreSQL")
url = url.set(drivername="postgresql+psycopg")


def migrate(**options):
    context.configure(**options)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    migrate(url=url, literal_binds=True)
elif context.config.attributes.get("review_connection") is not None:
    migrate(
        connection=context.config.attributes["review_connection"],
        version_table_schema="sp_review",
    )
else:
    engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        migrate(connection=connection)
