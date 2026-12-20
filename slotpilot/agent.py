"""Standalone chat endpoint. No direct calendar database connection."""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from anyio import to_thread
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from psycopg import Error
from pydantic import BaseModel, ConfigDict, Field

from . import access, dialogue, memory, scheduling
from .database import connection_pool
from .runtime import Run


@asynccontextmanager
async def lifespan(app):
    with connection_pool() as pool:
        app.state.pool = pool
        yield


app = FastAPI(title="SlotPilot Agent", version="0.8.0", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")
    request_id: UUID = Field(default_factory=uuid4)
    session_id: UUID | None = None
    approval: dict | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.exception_handler(Error)
def db_failure(request, exc):
    return JSONResponse({"detail": "Conversation store unavailable"}, 503)


def db(request, fn, *args):
    try:
        with request.app.state.pool.connection() as conn:
            return fn(conn, *args)
    except scheduling.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except scheduling.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc


def caller(
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if auth and len(request.headers.getlist("authorization")) == 1:
        actor = db(request, access.identify, auth.credentials)
        if actor:
            return actor, auth
    raise HTTPException(401, "Provide a valid bearer token")


Caller = Annotated[tuple, Depends(caller)]


@app.get("/agent/sessions/{session_id}")
def history(session_id: UUID, request: Request, user: Caller):
    return db(request, memory.session, user[0], session_id)


@app.post("/agent/chat")
async def chat(body: Chat, request: Request, user: Caller):
    actor, auth = user
    model = bool(os.getenv("AGENT_MODEL", "").strip())
    endpoint = bool(os.getenv("AGENT_MODEL_URL", "").strip())
    if model != endpoint or (
        not model and (os.getenv("AGENT_MODEL_KEY") or body.approval is not None)
    ):
        raise HTTPException(503, "Model configuration incomplete or unavailable")

    recent = []
    sid, state, cached = await to_thread.run_sync(
        db,
        request,
        memory.begin,
        actor,
        body.session_id,
        body.request_id,
        body.message,
        body.approval,
        recent,
    )
    if cached is not None:
        return cached
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    previous = state.pop("approved_target", None)
    if state and (
        "expires_at" not in state or datetime.fromisoformat(state["expires_at"]) <= now
    ):
        state = {}
    draft = state.get("draft", {})
    last = recent[-1] if recent else {}
    approval = body.approval
    text = " ".join(body.message.casefold().split()).removesuffix(".")
    affirmative = text in {
        "yes",
        "yeah",
        "yep",
        "confirm",
        "go ahead",
        "ok confirm",
        "avunu",
        "book it",
    } or (text == "cancel it" and bool(draft))
    if model and approval is None and affirmative:
        proposed = draft.get("proposal")
        required = {
            "book it": "book_appointment",
            "cancel it": "cancel_appointment",
        }.get(text)
        response = last.get("response", {})
        if (
            proposed
            and last.get("fresh")
            and response.get("status") == "confirm"
            and response.get("proposal") == proposed
            and response.get("target") == draft.get("target")
            and (not required or proposed["tool"] == required)
        ):
            approval = proposed
            previous = draft.get("target")
    message = dialogue.resolve(body.message, state, now)
    run = Run(body.model_copy(update={"message": message, "approval": approval}))
    run.previous = previous
    run.state = state
    run.recent = recent
    run.actor = str(actor)
    try:
        if (
            model
            and text in {"reject proposal", "discard proposal", "no"}
            and approval is None
        ):
            run.route = "deterministic"
            result = run.answer(
                "clarify", "No changes made. Any pending proposal has been discarded."
            )
        elif model and affirmative and not approval:
            run.route = "deterministic"
            result = run.answer(
                "clarify",
                "There is no matching current proposal. Please repeat the requested change.",
            )
        else:
            result = await execute(run, auth)
    except HTTPException as exc:
        result = run.answer("failed", exc.detail, code=exc.status_code)
    result["session_id"] = str(sid)
    updated = dialogue.update(state, message, result, now)
    try:
        await to_thread.run_sync(
            db, request, memory.finish, actor, sid, body.request_id, updated, result
        )
    except (Error, HTTPException):
        return run.unknown() | {"session_id": str(sid)}
    return result


async def execute(run, auth):
    url = os.getenv("SLOTPILOT_MCP_URL", "http://127.0.0.1:8001/mcp")
    unauthorized = False

    async def observe(response):
        nonlocal unauthorized
        if response.status_code == 401:
            unauthorized = True

    try:
        async with (
            asyncio.timeout(45),
            httpx.AsyncClient(
                headers={"Authorization": "Bearer " + auth.credentials},
                trust_env=False,
                follow_redirects=False,
                timeout=10,
                event_hooks={"response": [observe]},
            ) as client,
            streamable_http_client(url, http_client=client) as (reader, writer, _),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            return await run.run(session)
    except (ExceptionGroup, TimeoutError, httpx.HTTPError):
        if run.pending:
            return run.unknown()
        if unauthorized:
            raise HTTPException(401, "Invalid token") from None
        raise HTTPException(503, "Agent or MCP service unavailable") from None
