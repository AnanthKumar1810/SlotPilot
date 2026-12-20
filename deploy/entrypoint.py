"""Single-container launcher. Run python -m deploy.entrypoint at repository root."""

import asyncio
import os
import subprocess
import sys
from contextlib import asynccontextmanager, suppress
from urllib.parse import quote

import httpx
import psycopg
import uvicorn
from alembic import command
from alembic.config import Config
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from slotpilot import review_access
from slotpilot.access import provision

from . import guest, guest_store, release
from .interface import routes as interface_routes

SERVICES = {
    8000: "slotpilot.api:app",
    8001: "slotpilot.mcp_server:create_app",
    8002: "slotpilot.agent:app",
}
LIMIT = 131072


def bootstrap():
    url = os.environ["DATABASE_URL"]
    token = os.environ.pop("API_TOKEN", None)
    secondary = os.environ.pop("DEMO_PRIYA_TOKEN", None)
    # A transaction lock on a dedicated connection also serializes rolling starts.
    with psycopg.connect(url, connect_timeout=10) as db:
        db.execute("SET LOCAL lock_timeout='60s'")
        db.execute("SELECT pg_advisory_xact_lock(7092154501)")
        command.upgrade(Config("alembic.ini"), "head")
        guest_store.initialize(db)
        if db.execute("SELECT 1 FROM api_keys LIMIT 1").fetchone():
            return
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise RuntimeError(
                "Existing directory has no active keys. An administrator must "
                "issue a new key with python -m slotpilot.issue_key USER_UUID."
            )
        if not token:
            raise RuntimeError("API_TOKEN required for initial setup")
        if secondary and secondary == token:
            raise RuntimeError("Demo users require separate credentials")
        for n, name in enumerate(("organizer", "rahul", "priya"), 1):
            db.execute(
                "INSERT INTO users(id,email,timezone) VALUES (%s,%s,'Asia/Kolkata')",
                (f"00000000-0000-0000-0000-00000000000{n}", f"{name}@example.org"),
            )
        provision(db, "00000000-0000-0000-0000-000000000001", token)
        if secondary:
            provision(db, "00000000-0000-0000-0000-000000000003", secondary)


def start(port, target):
    # Never propagate the full host environment or the bootstrap key.
    keep = [
        "PATH",
        "LANG",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONUNBUFFERED",
        "SSL_CERT_FILE",
    ]
    if port in (8000, 8001):
        keep.append(review_access.KEY)
    if port == 8000:
        keep.append("READER_DATABASE_URL")
    if port == 8002:
        keep.extend(
            [
                "AGENT_MODEL",
                "AGENT_MODEL_URL",
                "AGENT_MODEL_KEY",
                "AGENT_EXPLICIT_ROUTING",
                "SLOTPILOT_DEMO_NAMES",
            ]
        )
    env = {k: os.environ[k] for k in keep if k in os.environ}
    key = "AGENT_DATABASE_URL" if port == 8002 else "API_DATABASE_URL"
    env["DATABASE_URL"] = os.getenv(key) or os.environ["DATABASE_URL"]
    args = [
        sys.executable,
        "-m",
        "uvicorn",
        target,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-access-log",
        "--no-proxy-headers",
        "--ws",
        "none",
    ]
    if port == 8001:
        args.append("--factory")
    return subprocess.Popen(args, env=env)


async def supervise(app):
    """Drain requests, reap siblings and let the container supervisor restart us."""
    while True:
        for port, child in zip(SERVICES, app.state.children, strict=True):
            code = child.poll()
            if code is not None:
                app.state.failure = f"Service on port {port} exited with code {code}"
                app.state.server.should_exit = True
                return
        await asyncio.sleep(0.5)


async def check_demo(app, token):
    """Opt-in, read-only calendar probe. Never log tokens or provider responses."""
    if not token:
        return
    stage = "startup"
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with asyncio.timeout(75):
            while not app.state.server.started:
                await asyncio.sleep(0.1)
            stage = "model configuration"
            if not (
                os.getenv("AGENT_MODEL_KEY")
                and os.getenv("AGENT_MODEL") == "gemini-3.1-flash-lite"
                and os.getenv("AGENT_MODEL_URL")
                == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            ):
                raise ValueError
            base = f"http://127.0.0.1:{app.state.server.config.port}"
            async with httpx.AsyncClient(
                headers={"Authorization": "Bearer " + token},
                trust_env=False,
                follow_redirects=False,
                timeout=50,
            ) as client:
                stage = "REST"
                (await client.get(base + "/appointments?limit=1")).raise_for_status()
                stage = "MCP"
                async with (
                    streamable_http_client(base + "/mcp", http_client=client) as (
                        r,
                        w,
                        _,
                    ),
                    ClientSession(r, w) as session,
                ):
                    await session.initialize()
                    if len((await session.list_tools()).tools) != 9:
                        raise ValueError
                    if (
                        await session.call_tool("list_appointments", {"limit": 1})
                    ).isError:
                        raise ValueError
                print(
                    "Demo check passed: REST and 9 MCP tools, including list read",
                    flush=True,
                )
                stage = "Gemini chat"
                reply = (
                    (
                        await client.post(
                            base + "/agent/chat", json={"message": "List my meetings"}
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                if (
                    reply.get("planner") != "model"
                    or reply.get("status") != "completed"
                    or not isinstance(reply.get("result", {}).get("appointments"), list)
                ):
                    raise ValueError
                stage = "chat history"
                from uuid import UUID

                sid = UUID(reply["session_id"])
                history = (
                    await client.get(f"{base}/agent/sessions/{sid}")
                ).raise_for_status()
                if history.json()["total"] != 1:
                    raise ValueError
                print("Demo check passed: Gemini list and chat history", flush=True)
    except Exception as exc:  # noqa: BLE001 - suppress sensitive client diagnostics
        print(f"Demo check failed at {stage} ({type(exc).__name__})", flush=True)


@asynccontextmanager
async def lifespan(app):
    children = []
    try:
        for port, target in SERVICES.items():
            children.append(start(port, target))
        app.state.children = children
        async with httpx.AsyncClient(
            trust_env=False, timeout=httpx.Timeout(60, connect=3)
        ) as client:
            app.state.client = client
            for _ in range(240):
                if any(p.poll() is not None for p in children):
                    raise RuntimeError("A SlotPilot service failed during startup")
                try:
                    responses = await asyncio.gather(
                        client.get("http://127.0.0.1:8000/ready"),
                        client.post("http://127.0.0.1:8001/mcp"),
                        client.get("http://127.0.0.1:8002/health"),
                    )
                    if [r.status_code for r in responses] == [200, 401, 200]:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError("SlotPilot services did not become ready")
            monitor = asyncio.create_task(supervise(app))
            probe = asyncio.create_task(
                check_demo(app, getattr(app.state, "probe_token", None))
            )
            app.state.probe_token = None
            check = asyncio.create_task(
                release.run(
                    app, *getattr(app.state, "release_args", (None, None, None))
                )
            )
            app.state.release_args = (None, None, None)
            guest.use_database = True
            janitor = asyncio.create_task(guest.cleanup())
            try:
                yield
            finally:
                guest.use_database = False
                janitor.cancel()
                with suppress(asyncio.CancelledError):
                    await janitor
                check.cancel()
                with suppress(asyncio.CancelledError):
                    await check
                probe.cancel()
                with suppress(asyncio.CancelledError):
                    await probe
                monitor.cancel()
                with suppress(asyncio.CancelledError):
                    await monitor
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


async def proxy(request: Request):
    if any(child.poll() is not None for child in request.app.state.children):
        return JSONResponse({"detail": "Service unavailable"}, 503)
    path = request.scope["path"]
    port = 8001 if path == "/mcp" else 8002 if path.startswith("/agent/") else 8000
    origins = request.headers.getlist("origin")
    host = request.headers.get("host", "")
    if port == 8001 and origins:
        expected = {"https://" + host}
        if host in {"localhost", "127.0.0.1"} or host.startswith(
            ("localhost:", "127.0.0.1:")
        ):
            expected.add("http://" + host)
        if len(origins) != 1 or origins[0] not in expected:
            return JSONResponse({"detail": "Invalid origin"}, 403)
    # Build from a fixed loopback origin. Never forward an external Host,
    # forwarded-* headers, cookies or hop headers.
    allowed = {
        "accept",
        "authorization",
        "content-type",
        "idempotency-key",
        "mcp-protocol-version",
        "mcp-session-id",
        "last-event-id",
    }
    headers = [(k, v) for k, v in request.headers.items() if k.lower() in allowed]
    if len(request.headers.getlist("authorization")) > 1:
        return JSONResponse({"detail": "Ambiguous credentials"}, 401)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > LIMIT:
            return JSONResponse({"detail": "Request too large"}, 413)
        body.extend(chunk)
    url = httpx.URL(
        f"http://127.0.0.1:{port}" + quote(path, safe="/"),
        query=request.scope["query_string"] or None,
    )
    client = request.app.state.client
    upstream = client.build_request(
        request.method, url, headers=headers, content=bytes(body)
    )
    try:
        response = await client.send(upstream, stream=True)
    except httpx.TransportError:
        return JSONResponse({"detail": "Upstream unavailable"}, 503)

    async def chunks():
        try:
            async for chunk in response.aiter_bytes():
                yield chunk
        finally:
            await response.aclose()

    fields = {
        "content-type",
        "www-authenticate",
        "mcp-session-id",
        "mcp-protocol-version",
        "allow",
        "retry-after",
    }
    outgoing = {k: v for k, v in response.headers.items() if k.lower() in fields}
    outgoing["Cache-Control"] = "no-store"
    return StreamingResponse(
        chunks(), status_code=response.status_code, headers=outgoing
    )


def main():
    port = int(os.getenv("PORT", "10000"))
    if port in SERVICES or not 0 < port <= 65535:
        raise ValueError("Select a public PORT other than 8000, 8001 and 8002")
    probe_token = None
    if os.getenv("SLOTPILOT_VERIFY_DEMO") == "1":
        probe_token = os.getenv("API_TOKEN")
    mode = os.getenv("SLOTPILOT_RELEASE_CHECK")
    args = (
        (mode, os.getenv("API_TOKEN"), os.getenv("DEMO_PRIYA_TOKEN"))
        if mode in {"voice", "booking", "both", "speech", "bilingual", "telugu"}
        else (None, None, None)
    )
    bootstrap()
    review_access.initialize()
    app = Starlette(
        routes=[
            *interface_routes,
            Route(
                "/{path:path}",
                proxy,
                methods=["HEAD", "GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            ),
        ],
        lifespan=lifespan,
    )
    config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=port,
        proxy_headers=False,
        access_log=False,
        ws="none",
        timeout_graceful_shutdown=5,
    )
    app.state.release_args = args
    del args
    app.state.probe_token = probe_token
    del probe_token
    app.state.failure = None
    server = app.state.server = uvicorn.Server(config)
    server.run()
    if app.state.failure:
        raise SystemExit(app.state.failure)
    if not server.started:
        raise SystemExit("Gateway failed to start")


if __name__ == "__main__":
    main()
