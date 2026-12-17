"""Local, single-organizer HTTP adapter."""

import os
import secrets
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import OperationalError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from . import scheduling as service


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
    token = os.environ["API_TOKEN"]
    if len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise RuntimeError(
            "Set API_TOKEN to a random ASCII token of at least 32 characters"
        )
    app.state.token = token.encode()
    app.state.actor = UUID(os.environ["ORGANIZER_ID"])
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


app = FastAPI(title="SlotPilot", version="0.1.0", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def actor(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if not credentials or not secrets.compare_digest(
        credentials.credentials.encode(), request.app.state.token
    ):
        raise HTTPException(
            401, "Invalid token", headers={"WWW-Authenticate": "Bearer"}
        )
    return request.app.state.actor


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
        row = conn.execute(
            "SELECT to_regclass('public.reservations') IS NOT NULL AS ok"
        ).fetchone()
        if (
            not row["ok"]
            or not conn.execute(
                "SELECT 1 FROM users WHERE id=%s", (request.app.state.actor,)
            ).fetchone()
        ):
            raise HTTPException(503, "Setup incomplete")
    return {"status": "ready"}


@app.post("/appointments", status_code=201)
def book(
    request: Request, body: Booking, user: Annotated[UUID, Depends(actor)]
) -> Appointment:
    return run(request, service.book, user, **body.model_dump())


@app.get("/appointments/{appointment_id}")
def get(
    request: Request, appointment_id: UUID, user: Annotated[UUID, Depends(actor)]
) -> Appointment:
    return run(request, service.get, user, appointment_id)


@app.patch("/appointments/{appointment_id}")
def reschedule(
    request: Request,
    appointment_id: UUID,
    body: Interval,
    user: Annotated[UUID, Depends(actor)],
) -> Appointment:
    return run(request, service.reschedule, user, appointment_id, **body.model_dump())


@app.delete("/appointments/{appointment_id}")
def cancel(
    request: Request, appointment_id: UUID, user: Annotated[UUID, Depends(actor)]
) -> Appointment:
    return run(request, service.cancel, user, appointment_id)
