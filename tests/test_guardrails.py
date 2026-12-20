from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from slotpilot.guardrails import _REPORTS, _read_only, _validate, run_report
from slotpilot.scheduling import book, cancel


def test_scoped_summaries(dsn, committed):
    first, second, _ = committed
    start = datetime.now(UTC) + timedelta(days=1)
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        for actor in (first, second):
            for n in range(3):
                at = start + timedelta(hours=n)
                meeting = book(
                    db, actor, f"Review {n}", at, at + timedelta(minutes=30), []
                )
                if n == 0:
                    cancel(db, actor, meeting["id"])
        db.commit()
        upcoming = run_report(db, first, "upcoming")
        assert [item["title"] for item in upcoming] == ["Review 1", "Review 2"]
        assert run_report(db, first, "upcoming", 1) == upcoming[:1]
        cancelled = run_report(db, first, "cancelled")
        assert len(cancelled) == 1 and cancelled[0]["cancelled"]
        assert cancelled[0]["id"] != run_report(db, second, "cancelled")[0]["id"]


def test_read_only_enforced_and_reset(dsn):
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction), _read_only(db):
            db.execute("UPDATE appointments SET cancelled=true WHERE false")
        assert (
            db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
            == "off"
        )


def test_refuse_existing_transaction(conn):
    with pytest.raises(ValueError, match="fresh transaction"):
        run_report(conn, uuid4(), "upcoming")


def test_invalid_arguments_rejected_before_query(conn):
    for report, limit in [
        ("SELECT 1", 1),
        ("cancelled", False),
        ("upcoming", 101),
        ("cancelled", 0),
    ]:
        with pytest.raises(ValueError, match="Unknown report|Limit"):
            run_report(conn, uuid4(), report, limit)


def test_ast_rejects_template_drift():
    query = _REPORTS["cancelled"]
    for bad in [
        query + "; SELECT 1",
        query.replace("organizer_id = %(actor)s AND ", ""),
        query.replace("public.appointments", "public.api_keys"),
        query.replace("title", "lower(title)"),
        query + " FOR UPDATE",
        query.replace("LIMIT %(limit)s", "LIMIT 5000"),
        "DELETE FROM appointments",
    ]:
        with pytest.raises(ValueError):
            _validate(bad)


def test_validation_cache_retains_only_approved_templates():
    _validate.cache_clear()
    _validate(_REPORTS["upcoming"])
    _validate(_REPORTS["upcoming"])
    assert _validate.cache_info().hits == 1
    assert _validate.cache_info().maxsize == 8
    with pytest.raises(ValueError):
        _validate("DELETE FROM appointments")
    assert _validate.cache_info().currsize == 1
