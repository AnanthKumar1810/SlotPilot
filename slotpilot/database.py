import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def connection_pool(url=None):
    return ConnectionPool(
        url or os.environ["DATABASE_URL"],
        check=ConnectionPool.check_connection,
        min_size=1,
        max_size=8,
        timeout=4,
        open=False,
        kwargs={
            "row_factory": dict_row,
            "connect_timeout": 3,
            "options": "-c statement_timeout=5000 -c timezone=UTC",
        },
    )
