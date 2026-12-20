"""Exercise report transitions and sample gateway reads on an isolated calendar."""

import argparse
import asyncio
import json
import math
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import httpx


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


async def lifecycle(client, report):
    title = "Evidence " + report["run_id"]
    start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=28)
    payload = {
        "title": title,
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(minutes=15)).isoformat(),
    }
    report["cleanup"] = "check fixture manually if creation was interrupted"
    reply = await client.post(
        "/appointments", json=payload, headers={"Idempotency-Key": report["run_id"]}
    )
    check(reply.status_code == 201, f"Fixture creation returned {reply.status_code}")
    saved = reply.json()
    check(saved["title"] == title, "Unexpected fixture title")
    uid = str(UUID(saved["id"]))

    async def verify(kind, expected):
        rows = (
            (await client.get(f"/reports/{kind}?limit=100")).raise_for_status().json()
        )
        matching = [row for row in rows if row["id"] == uid]
        check(len(matching) == int(expected), f"Unexpected {kind} report membership")
        if expected:
            row = matching[0]
            check(
                row["title"] == title
                and row["cancelled"] is (kind == "cancelled")
                and datetime.fromisoformat(row["starts_at"]) == start,
                f"Incorrect {kind} report record",
            )

    try:
        await verify("upcoming", True)
        await verify("cancelled", False)
        report["checks"].append("Future booking appears only in upcoming")
    finally:
        path = f"/appointments/{uid}"
        current = (await client.get(path)).raise_for_status().json()
        check(current == saved, "Fixture changed. Review manually before cancellation")
        result = (await client.delete(path)).raise_for_status().json()
        check(result["id"] == uid and result["cancelled"], "Cancellation failed")
        report["cleanup"] = "cancelled"
    await verify("upcoming", False)
    await verify("cancelled", True)
    report["checks"].append("Same ID moves to cancelled")
    for path in ["/reports/upcoming?limit=101", "/reports/unknown"]:
        check((await client.get(path)).status_code == 422, "Expected HTTP 422")
        report["checks"].append(f"{path} rejected with 422")


async def sample(client, path, count, concurrency):
    gate = asyncio.Semaphore(concurrency)

    async def read():
        async with gate:
            started = perf_counter()
            try:
                response = await client.get(path)
                elapsed = (perf_counter() - started) * 1000
                if response.status_code == 200 and isinstance(response.json(), list):
                    return elapsed
            except (httpx.HTTPError, ValueError):
                pass
            return None

    for _ in range(3):
        check(await read() is not None, "Warmup failed")
    values = await asyncio.gather(*(read() for _ in range(count)))
    times = sorted(t for t in values if t is not None)

    def percentile(p):
        return round(times[math.ceil(len(times) * p / 100) - 1], 3) if times else None

    return {
        "path": path,
        "concurrency": concurrency,
        "attempts": count,
        "errors": count - len(times),
        "p50_ms": percentile(50),
        "p95_ms": percentile(95),
    }


async def run(args, origin, report):
    async with httpx.AsyncClient(
        base_url=origin,
        headers={"Authorization": "Bearer " + os.environ["API_TOKEN"]},
        timeout=10,
        trust_env=False,
        follow_redirects=False,
    ) as client:
        await lifecycle(client, report)
        for path in ["/appointments?limit=10", "/reports/upcoming?limit=10"]:
            for concurrency in (1, 4):
                report["samples"].append(
                    await sample(client, path, args.samples, concurrency)
                )
        check(not any(row["errors"] for row in report["samples"]), "Read errors")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=50)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    origin = httpx.URL(os.getenv("BASE_URL", ""))
    if not (
        origin.host
        and origin.path == "/"
        and not (origin.query or origin.fragment or origin.userinfo)
        and (
            origin.scheme == "https"
            or (
                origin.scheme == "http"
                and origin.host in {"localhost", "127.0.0.1", "::1"}
            )
        )
        and os.getenv("API_TOKEN")
        and 4 <= args.samples <= 500
    ):
        parser.error(
            "Set BASE_URL to a trusted HTTPS or loopback origin, set API_TOKEN and use 4–500 samples"
        )
    report = {
        "run_id": uuid4().hex,
        "started_utc": datetime.now(UTC).isoformat(),
        "checks": [],
        "samples": [],
        "passed": False,
    }
    try:
        asyncio.run(run(args, origin, report))
        report["passed"] = True
    except RuntimeError as exc:
        report["failure"] = str(exc)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        report["failure"] = type(exc).__name__
    data = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(data, encoding="utf-8")
    print(data, end="")
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
