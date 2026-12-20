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


def test_ten_shared_participant_moves(dsn, committed):
    from slotpilot.scheduling import reschedule

    start = datetime(2035, 5, 1, 12, tzinfo=UTC)
    step = timedelta(hours=1)
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        ids = [
            book(
                db,
                committed[i],
                "Review",
                start + i * step,
                start + (i + 1) * step,
                [committed[2]],
            )["id"]
            for i in range(2)
        ]
    gate = Barrier(10, timeout=15)

    def move(n):
        i = n % 2
        with psycopg.connect(
            dsn, row_factory=dict_row, options="-c statement_timeout=10000"
        ) as db:
            gate.wait()
            try:
                reschedule(db, committed[i], ids[i], start + 3 * step, start + 4 * step)
                return "won"
            except Conflict:
                return "conflict"

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(move, range(10)))
    assert results.count("won") == 1 and results.count("conflict") == 9
