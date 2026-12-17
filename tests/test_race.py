from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import psycopg
from psycopg.rows import dict_row

from slotpilot.scheduling import Conflict, book


def test_one_winner(dsn, committed, conn):
    gate = Barrier(20, timeout=20)
    start = datetime(2035, 1, 1, tzinfo=UTC)

    def attempt(n):
        with psycopg.connect(
            dsn, row_factory=dict_row, options="-c statement_timeout=10000"
        ) as db:
            gate.wait()
            try:
                book(
                    db,
                    committed[n % 2],
                    "Review",
                    start,
                    start + timedelta(hours=1),
                    [committed[2]],
                )
                return True
            except Conflict:
                return False

    with ThreadPoolExecutor(max_workers=20) as pool:
        assert sum(pool.map(attempt, range(20))) == 1
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM appointments WHERE organizer_id=ANY(%s)",
            (committed,),
        ).fetchone()["n"]
        == 1
    )
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM reservations WHERE user_id=ANY(%s)", (committed,)
        ).fetchone()["n"]
        == 2
    )
