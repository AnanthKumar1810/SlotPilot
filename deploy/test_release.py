"""Manual disposable-gateway integration test, including cleanup."""

import asyncio
import os

from .release import approved_booking, isolation
from .reviewer import client


async def main():
    if os.environ["BASE_URL"] != "http://127.0.0.1:10000":
        raise RuntimeError("Use a fresh loopback gateway")
    async with (
        client(os.environ["API_TOKEN"]) as a,
        client(os.environ["DEMO_PRIYA_TOKEN"]) as b,
    ):
        await isolation(a, b)
        await approved_booking(a)
        assert (await a.get("/appointments")).json() == []


if __name__ == "__main__":
    asyncio.run(main())
