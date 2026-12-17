"""Standalone chat endpoint. No direct calendar database connection."""

import asyncio
import os
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field

from .runtime import Run

app = FastAPI(title="SlotPilot Agent", version="0.4.0")
bearer = HTTPBearer(auto_error=False)


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000)
    request_id: UUID = Field(default_factory=uuid4)
    approval: dict | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/agent/chat")
async def chat(
    body: Chat,
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if not auth or len(request.headers.getlist("authorization")) != 1:
        raise HTTPException(401, "Provide a single bearer token")
    url = os.getenv("SLOTPILOT_MCP_URL", "http://127.0.0.1:8001/mcp")
    model = bool(os.getenv("AGENT_MODEL", "").strip())
    endpoint = bool(os.getenv("AGENT_MODEL_URL", "").strip())
    if model != endpoint or (
        not model and (os.getenv("AGENT_MODEL_KEY") or body.approval is not None)
    ):
        raise HTTPException(503, "Model configuration incomplete or unavailable")
    run = Run(body)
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
