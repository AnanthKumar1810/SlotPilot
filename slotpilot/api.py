"""Multi-organizer HTTP adapter."""

import os
from contextlib import ExitStack, asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import Error

from . import access, guardrails, members, review_access
from . import scheduling as service
from .availability import availability
from .database import connection_pool
from .schemas import Appointment, Booking, Interval, Member, Options, Window


@asynccontextmanager
async def lifespan(app):
    with ExitStack() as stack:
        pool = stack.enter_context(connection_pool())
        url = os.getenv("READER_DATABASE_URL")
        app.state.reader = stack.enter_context(connection_pool(url)) if url else pool
        app.state.pool = pool
        yield


app = FastAPI(title="SlotPilot", version="0.8.0", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def actor(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if credentials and len(request.headers.getlist("authorization")) == 1:
        if credentials.credentials.startswith("sp_review_") and run(
            request, review_access.authenticate, credentials.credentials
        ):
            request.state.review_calendar = True
            return review_access.OWNER
        user = run(request, access.identify, credentials.credentials)
        if user:
            return user
    raise HTTPException(401, "Invalid token", headers={"WWW-Authenticate": "Bearer"})


@app.exception_handler(Error)
def unavailable(request, exc):
    return JSONResponse({"detail": "Database unavailable. Retry shortly."}, 503)


def run(request, operation, *args, **kwargs):
    try:
        with request.app.state.pool.connection() as conn:
            if getattr(request.state, "review_calendar", False):
                review_access.select_calendar(conn)
            return operation(conn, *args, **kwargs)
    except service.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/health")
def health():
    return {"status": "ok"}


@app.head("/ready", include_in_schema=False)
@app.get("/ready")
def ready(request: Request):
    with request.app.state.pool.connection() as conn:
        if not conn.execute(
            "SELECT 1 WHERE to_regclass('public.chat_sessions') IS NOT NULL AND to_regclass('public.api_keys') IS NOT NULL AND to_regclass('public.receipts') IS NOT NULL AND to_regclass('public.reservations') IS NOT NULL"
        ).fetchone():
            raise HTTPException(503, "Setup incomplete")
        if not conn.execute("SELECT 1 FROM api_keys LIMIT 1").fetchone():
            raise HTTPException(503, "No keys provisioned")
    with request.app.state.reader.connection() as reader:
        reader.execute("SELECT 1").fetchone()
    return {"status": "ready"}


User = Annotated[UUID, Depends(actor)]
Key = Annotated[str | None, Header(alias="Idempotency-Key")]


@app.post("/appointments", status_code=201)
def book(request: Request, body: Booking, user: User, key: Key = None) -> Appointment:
    return run(request, access.mutate, user, key, service.book, **body.model_dump())


@app.get("/appointments")
def listing(
    request: Request,
    user: User,
    include_cancelled: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[Appointment]:
    return run(
        request,
        members.list_appointments,
        user,
        include_cancelled=include_cancelled,
        limit=limit,
        offset=offset,
        invited=True,
    )


@app.get("/appointments/{appointment_id}")
def get(request: Request, appointment_id: UUID, user: User) -> Appointment:
    return run(request, service.get, user, appointment_id, invited=True)


@app.patch("/appointments/{appointment_id}")
def reschedule(
    request: Request, appointment_id: UUID, body: Interval, user: User, key: Key = None
) -> Appointment:
    return run(
        request,
        access.mutate,
        user,
        key,
        service.reschedule,
        appointment_id=appointment_id,
        **body.model_dump(),
    )


@app.delete("/appointments/{appointment_id}")
def cancel(
    request: Request, appointment_id: UUID, user: User, key: Key = None
) -> Appointment:
    return run(
        request, access.mutate, user, key, service.cancel, appointment_id=appointment_id
    )


@app.post("/appointments/{appointment_id}/members")
def invite(
    request: Request, appointment_id: UUID, body: Member, user: User, key: Key = None
) -> Appointment:
    return run(
        request,
        access.mutate,
        user,
        key,
        members.add_member,
        appointment_id=appointment_id,
        member_id=body.member_id,
    )


@app.delete("/appointments/{appointment_id}/members/me")
def leave(
    request: Request, appointment_id: UUID, user: User, key: Key = None
) -> Appointment:
    return run(
        request,
        access.mutate,
        user,
        key,
        members.remove_member,
        appointment_id=appointment_id,
        member_id=user,
    )


@app.delete("/appointments/{appointment_id}/members/{member_id}")
def remove(
    request: Request, appointment_id: UUID, member_id: UUID, user: User, key: Key = None
) -> Appointment:
    if member_id == user:
        raise HTTPException(404, "Use the self-leave route")
    return run(
        request,
        access.mutate,
        user,
        key,
        members.remove_member,
        appointment_id=appointment_id,
        member_id=member_id,
    )


@app.post("/availability")
def check(request: Request, body: Window, user: User) -> Options:
    """Check the entire window and suggest free intervals within it."""
    return run(request, availability, user, **body.model_dump())


@app.get("/reports/{report}")
def report_data(request: Request, user: User, report: str, limit: int = 50):
    if getattr(request.state, "review_calendar", False):
        raise HTTPException(403, "Organizer reports unavailable in the reviewer sandbox")
    try:
        with request.app.state.reader.connection() as conn:
            return guardrails.run_report(conn, user, report, limit)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
