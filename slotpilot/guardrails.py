"""Fixed reports only. No SQL, table names or column names come from the client."""

from contextlib import contextmanager
from functools import lru_cache
from types import MappingProxyType
from uuid import UUID

from psycopg.pq import TransactionStatus
from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

_REPORTS = MappingProxyType(
    {
        "upcoming": """SELECT id, title, starts_at, ends_at, cancelled
                   FROM public.appointments
                   WHERE organizer_id = %(actor)s AND NOT cancelled
                     AND starts_at >= CURRENT_TIMESTAMP
                   ORDER BY starts_at, id LIMIT %(limit)s""",
        "cancelled": """SELECT id, title, starts_at, ends_at, cancelled
                    FROM public.appointments
                    WHERE organizer_id = %(actor)s AND cancelled
                    ORDER BY starts_at DESC, id LIMIT %(limit)s""",
    }
)


@lru_cache(maxsize=8)
def _validate(query: str) -> None:
    """Fail closed if a future template changes scope or adds an operation."""
    try:
        statements = parse(query, read="postgres")
    except SqlglotError as exc:
        raise ValueError("Invalid report template") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError("Expected one report SELECT")
    tree = statements[0]
    allowed = {"expressions", "from_", "where", "order", "limit"}
    if {key for key, value in tree.args.items() if value is not None} != allowed:
        raise ValueError("Unexpected report clause")

    def sql(node):
        return node.sql(dialect="postgres")

    if (
        [sql(col) for col in tree.expressions]
        != ["id", "title", "starts_at", "ends_at", "cancelled"]
        or sql(tree.args["from_"]) != "FROM public.appointments"
        or sql(tree.args["where"])
        not in {
            "WHERE organizer_id = %(actor)s AND NOT cancelled AND starts_at >= CURRENT_TIMESTAMP",
            "WHERE organizer_id = %(actor)s AND cancelled",
        }
        or sql(tree.args["order"])
        not in {"ORDER BY starts_at, id", "ORDER BY starts_at DESC, id"}
        or sql(tree.args["limit"]) != "LIMIT %(limit)s"
    ):
        raise ValueError("Unapproved report structure")


@contextmanager
def _read_only(conn):
    # SET TRANSACTION must precede queries. Do not silently join a writable transaction.
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Reports require a fresh transaction")
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '2s'")
        if (
            conn.execute("SHOW transaction_read_only").fetchone()[
                "transaction_read_only"
            ]
            != "on"
        ):
            raise RuntimeError("Read-only transaction unavailable")
        yield


def run_report(conn, actor: UUID, report: str, limit: int = 50) -> list[dict]:
    """Use the authenticated actor and a fresh psycopg dict_row connection."""
    if not isinstance(actor, UUID):
        raise TypeError("Missing organizer")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be 1 to 100")
    if not isinstance(report, str) or report not in _REPORTS:
        raise ValueError("Unknown report")
    query = _REPORTS[report]
    _validate(query)
    with _read_only(conn):
        return conn.execute(query, {"actor": actor, "limit": limit}).fetchall()
