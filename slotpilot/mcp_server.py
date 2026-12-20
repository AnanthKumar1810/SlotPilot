"""Standalone authenticated Streamable HTTP transport for SlotPilot."""

import json
import os
import re
from contextlib import asynccontextmanager
from contextvars import ContextVar

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent
from psycopg import Error
from pydantic import ValidationError, validate_call
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import access, members, review_access, scheduling
from .availability import availability
from .database import connection_pool
from .schemas import Appointment, Options
from .tools import register

identity = ContextVar("authenticated_organizer")


def reply(data, error=False):
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(data))],
        structuredContent=data,
        isError=error,
    )


def failure(status, detail):
    return reply({"status": status, "detail": detail}, True)


class SchedulingServer(FastMCP):
    """Use the SDK for discovery and transport. Validate exact JSON arguments
    without reinterpreting strings as embedded JSON or dropping unknown fields.
    """

    def __init__(self):
        super().__init__(
            "SlotPilot",
            stateless_http=True,
            json_response=True,
            max_request_body_size=131072,
        )
        if os.getenv("SLOTPILOT_COMPOSE") == "1":
            self.settings.transport_security.allowed_hosts.append("mcp:8001")
        for host in os.getenv("SLOTPILOT_ALLOWED_HOSTS", "").split(","):
            host = host.strip()
            if host:
                if not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]{1,5})?", host):
                    raise ValueError("Use exact MCP hosts without schemes")
                self.settings.transport_security.allowed_hosts.append(host)
        self.handlers = {}

    def add_tool(self, fn, name=None, **kwargs):
        super().add_tool(fn, name=name, **kwargs)
        self.handlers[name or fn.__name__] = validate_call(fn)

    async def call_tool(self, name, arguments):
        if name not in self.handlers:
            return failure(404, "Unknown tool")
        try:
            return await self.handlers[name](**arguments)
        except ValidationError:
            return failure(422, "Invalid tool arguments. Check the tool schema.")
        except Exception:  # noqa: BLE001 - sanitize unexpected failures at the protocol boundary
            # The SDK may otherwise relay an exception string to the client.
            return failure(500, "Unable to complete tool call")


def dispatch(operation, write, key, params):
    pool, actor, review = identity.get()
    try:
        with pool.connection() as conn:
            if review:
                review_access.select_calendar(conn)
            if write:
                result = access.mutate(conn, actor, key, operation, **params)
            else:
                result = operation(conn, actor, **params)
            if operation is members.list_appointments:
                return reply(
                    {
                        "appointments": [
                            Appointment.model_validate(a).model_dump(mode="json")
                            for a in result
                        ]
                    }
                )
            model = Options if operation is availability else Appointment
            return reply(model.model_validate(result).model_dump(mode="json"))
    except scheduling.Conflict as exc:
        return failure(409, str(exc))
    except scheduling.NotFound as exc:
        return failure(404, str(exc))
    except ValidationError:
        return failure(500, "Invalid scheduling response")
    except ValueError as exc:
        return failure(422, str(exc))
    except Error:
        return failure(503, "Database unavailable. Retry shortly.")


async def execute(operation, *, write, key, **params):
    return await to_thread.run_sync(dispatch, operation, write, key, params)


class BearerAuth:
    def __init__(self, app, pool):
        self.app = app
        self.pool = pool

    def lookup(self, token):
        with self.pool.connection() as conn:
            if review_access.authenticate(conn, token):
                return review_access.OWNER, True
            return access.identify(conn, token), False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        auth = Headers(scope=scope).getlist("authorization")
        fields = auth[0].split() if len(auth) == 1 else []
        actor = None
        if len(fields) == 2 and fields[0].lower() == "bearer":
            try:
                actor, review = await to_thread.run_sync(self.lookup, fields[1])
            except Error:
                return await JSONResponse({"detail": "Database unavailable"}, 503)(
                    scope, receive, send
                )
        if not actor:
            return await JSONResponse(
                {"detail": "Invalid token"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, send)
        binding = identity.set((self.pool, actor, review))
        try:
            await self.app(scope, receive, send)
        finally:
            identity.reset(binding)


def create_app():
    server = SchedulingServer()
    register(server, execute)
    transport = server.streamable_http_app()
    pool = connection_pool()
    sdk_lifespan = transport.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        with pool:
            async with sdk_lifespan(app) as state:
                yield state

    transport.router.lifespan_context = lifespan
    transport.add_middleware(BearerAuth, pool=pool)
    return transport
