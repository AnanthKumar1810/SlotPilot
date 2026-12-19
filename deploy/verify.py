"""Check the externally visible boundary using synthetic data only."""

import asyncio
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


async def main():
    url = httpx.URL(os.environ["BASE_URL"])
    require(
        url.host
        and not (url.userinfo or url.query or url.fragment)
        and url.path == "/"
        and (
            url.scheme == "https"
            or (url.scheme == "http" and url.host in ("127.0.0.1", "localhost"))
        ),
        "Provide an HTTPS origin or local development address",
    )
    base = str(url).rstrip("/")
    async with httpx.AsyncClient(
        timeout=55, trust_env=False, follow_redirects=False
    ) as c:
        require((await c.get(base + "/ready")).status_code == 200, "Readiness failed")
        require(
            (await c.post(base + "/mcp")).status_code == 401,
            "Anonymous MCP request accepted",
        )
        require(
            (await c.get(base + "/appointments")).status_code == 401,
            "Anonymous REST request accepted",
        )
        c.headers["Authorization"] = "Bearer " + os.environ["API_TOKEN"]
        require(
            (
                await c.post(
                    base + "/mcp", headers={"Origin": "https://outside.invalid"}
                )
            ).status_code
            == 403,
            "MCP origin check failed",
        )
        for path in ["/appointments?limit=1", "/reports/upcoming?limit=1"]:
            require(
                isinstance((await c.get(base + path)).raise_for_status().json(), list),
                "Invalid REST response",
            )
        async with (
            streamable_http_client(base + "/mcp", http_client=c) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            require(
                len((await session.list_tools()).tools) == 9, "MCP discovery failed"
            )
            require(
                not (
                    await session.call_tool("list_appointments", {"limit": 1})
                ).isError,
                "MCP read failed",
            )
        reply = (
            (await c.post(base + "/agent/chat", json={"message": "List my meetings"}))
            .raise_for_status()
            .json()
        )
        require(reply["status"] == "completed", "Agent read failed")
        history = (
            (await c.get(base + "/agent/sessions/" + reply["session_id"]))
            .raise_for_status()
            .json()
        )
        require(history["total"] == 1, "Chat history failed")
        print(
            "Verified readiness, authentication, origin, REST, reports, 9 MCP tools, chat and persistence."
        )


if __name__ == "__main__":
    asyncio.run(main())
