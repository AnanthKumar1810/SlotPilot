"""Multi-organizer HTTP adapter."""

import os
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import OperationalError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from . import access, members
from . import scheduling as service
from .availability import availability


class Interval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class Booking(Interval):
    title: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")
    member_ids: list[UUID] = Field(default_factory=list, max_length=50)


class Appointment(Booking):
    id: UUID
    organizer_id: UUID
    cancelled: bool


@asynccontextmanager
async def lifespan(app):
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=8,
        timeout=4,
        open=False,
        kwargs={
            "row_factory": dict_row,
            "connect_timeout": 3,
            "options": "-c statement_timeout=5000 -c timezone=UTC",
        },
    ) as pool:
        app.state.pool = pool
        yield


app = FastAPI(title="SlotPilot", version="0.2.0", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def actor(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if credentials:
        user = run(request, access.identify, credentials.credentials)
        if user:
            return user
    raise HTTPException(401, "Invalid token", headers={"WWW-Authenticate": "Bearer"})


@app.exception_handler(OperationalError)
def unavailable(request, exc):
    return JSONResponse({"detail": "Database unavailable. Retry shortly."}, 503)


def run(request, operation, *args, **kwargs):
    try:
        with request.app.state.pool.connection() as conn:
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


@app.get("/ready")
def ready(request: Request):
    with request.app.state.pool.connection() as conn:
        if not conn.execute(
            "SELECT 1 WHERE to_regclass('public.api_keys') IS NOT NULL AND to_regclass('public.receipts') IS NOT NULL AND to_regclass('public.reservations') IS NOT NULL"
        ).fetchone():
            raise HTTPException(503, "Setup incomplete")
        if not conn.execute("SELECT 1 FROM api_keys LIMIT 1").fetchone():
            raise HTTPException(503, "No keys provisioned")
    return {"status": "ready"}


User = Annotated[UUID, Depends(actor)]
Key = Annotated[str | None, Header(alias="Idempotency-Key")]


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: UUID


class Window(Interval):
    member_ids: list[UUID] = Field(default_factory=list, max_length=50)
    duration_minutes: int = Field(default=30, strict=True, ge=1, le=1440)
    limit: int = Field(default=5, strict=True, ge=1, le=20)


class Options(BaseModel):
    available: bool
    slots: list[Interval]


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
    )


@app.get("/appointments/{appointment_id}")
def get(request: Request, appointment_id: UUID, user: User) -> Appointment:
    return run(request, service.get, user, appointment_id)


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


@app.delete("/appointments/{appointment_id}/members/{member_id}")
def remove(
    request: Request, appointment_id: UUID, member_id: UUID, user: User, key: Key = None
) -> Appointment:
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
