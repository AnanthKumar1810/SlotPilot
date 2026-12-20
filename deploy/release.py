"""Opt-in checks on the isolated SlotPilot Render demo. Never log credentials."""

import asyncio
import base64
import os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx

from .reviewer import isolation
from .timbre import validate_audio
from .verify import require

HOST = "slotpilot-review-5ysi.onrender.com"
GUESTS = {f"00000000-0000-0000-0000-00000000000{i}" for i in (2, 3)}


async def approved_booking(client):
    message = "Find a 45-minute slot with Rahul and Priya tomorrow afternoon, then book the second one"
    payload = {"message": message, "request_id": str(uuid4())}

    async def chat():
        return (
            (await client.post("/agent/chat", json=payload)).raise_for_status().json()
        )

    preview = await chat()
    require(
        preview["status"] == "confirm" and preview["planner"] == "deterministic",
        "Missing preview",
    )
    proposal = preview["proposal"]
    args = proposal["arguments"]
    slot = preview["result"]["slots"][1]
    require(
        proposal["tool"] == "book_appointment"
        and set(args["member_ids"]) == GUESTS
        and args["title"] == "Team meeting"
        and all(slot[k] == args[k] for k in ("starts_at", "ends_at"))
        and datetime.fromisoformat(slot["ends_at"])
        - datetime.fromisoformat(slot["starts_at"])
        == timedelta(minutes=45),
        "Unexpected proposal",
    )
    payload.update(session_id=preview["session_id"], approval=proposal)
    try:
        done = await chat()
    except httpx.TransportError:
        done = await chat()  # Replay the same request ID only.
    require(
        done["status"] == "completed" and done["planner"] == "approval",
        "Approval failed",
    )
    record = done["result"]
    path = "/appointments/" + str(UUID(record["id"]))
    try:
        saved = (await client.get(path)).raise_for_status().json()
        require(
            saved == record
            and not saved["cancelled"]
            and saved["title"] == args["title"]
            and set(saved["member_ids"]) == GUESTS
            and all(
                datetime.fromisoformat(saved[k]) == datetime.fromisoformat(args[k])
                for k in ("starts_at", "ends_at")
            ),
            "Read-back mismatch",
        )
        require((await chat()) == done, "Replay mismatch")
    finally:
        (await client.delete(path)).raise_for_status()
        require(
            (await client.get(path)).raise_for_status().json()["cancelled"],
            "Cleanup failed",
        )
    print(
        "Release PASS public chat preview, approval, REST read-back, replay and cancellation",
        flush=True,
    )


async def check_voice(client):
    # Short, synthetic English speech generated offline with Flite.
    audio = base64.b64decode((Path(__file__).parent / "fixtures/list.b64").read_bytes())
    result = await client.post(
        "/review/voice", headers={"Content-Type": "audio/wav"}, content=audio
    )
    print("Release voice HTTP", result.status_code, flush=True)
    text = result.raise_for_status().json()["text"].casefold()
    require("meeting" in text and "list" in text, "Unexpected transcript")
    print("Release PASS Gnani speech recognition on synthetic clip", flush=True)


async def run(app, mode, owner, other):
    if (
        mode not in {"booking", "voice", "both", "speech", "bilingual", "telugu"}
        or not owner
    ):
        return
    if (
        os.getenv("RENDER_EXTERNAL_HOSTNAME") != HOST
        or os.getenv("SLOTPILOT_DEMO_NAMES") != "1"
    ):
        print("Release check skipped outside the designated demo", flush=True)
        return

    def client(token):
        return httpx.AsyncClient(
            base_url="https://" + HOST,
            headers={"Authorization": "Bearer " + token},
            trust_env=False,
            follow_redirects=False,
            timeout=55,
        )

    stage = "public readiness"
    try:
        while not app.state.server.started:
            await asyncio.sleep(0.25)
        await asyncio.sleep(18)
        async with client(owner) as organizer:
            (await organizer.get("/ready")).raise_for_status()
            if mode in {"booking", "both"}:
                stage = "MCP booking and isolation"
                require(other and owner != other, "Missing second account")
                async with client(other) as guest:
                    await isolation(organizer, guest)
                print(
                    "Release PASS public MCP booking, 409 conflict, cross-user isolation and cancellation",
                    flush=True,
                )
                stage = "agent booking"
                await approved_booking(organizer)
            if mode in {"voice", "both"}:
                stage = "Gnani"
                await check_voice(organizer)
            if mode in {"bilingual", "telugu"}:
                from . import audio_check

                stage = "AudioCheck"
                await audio_check.run(organizer, mode)
            if mode == "speech":
                stage = "Timbre"
                response = await organizer.post(
                    "/review/speak",
                    content="Which time works for you?",
                    headers={"Content-Type": "text/plain"},
                )
                print("Release speech HTTP", response.status_code, flush=True)
                validate_audio(response.raise_for_status().content)
                print("Release PASS Gnani Timbre returned valid PCM speech", flush=True)
    except Exception as exc:  # noqa: BLE001 - log only a safe category
        print(f"Release FAIL {stage} ({type(exc).__name__})", flush=True)
