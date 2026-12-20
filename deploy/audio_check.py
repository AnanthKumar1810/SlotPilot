"""Opt-in, synthetic speech checks for the isolated Render calendar only."""

import asyncio
import re
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx

from .timbre import validate_audio
from .verify import require

IST = ZoneInfo("Asia/Kolkata")
RAHUL = "00000000-0000-0000-0000-000000000002"


async def spoken(client, phrase, tag):
    audio = await client.post(
        "/review/speak", content=phrase.encode(), headers={"Content-Type": "text/plain"}
    )
    validate_audio(audio.raise_for_status().content)
    response = await client.post(
        "/review/voice", content=audio.content, headers={"Content-Type": "audio/wav"}
    )
    text = response.raise_for_status().json()["text"]
    # Only log transcripts of the fixed synthetic fixtures below.
    safe = re.sub(r"[^\w .?!,'\u0c00-\u0c7f-]", "", text)[:120]
    print("AudioCheck", tag, "synthetic transcript", safe, flush=True)
    return text


async def scenario(client, lang, prompts):
    session = None

    async def turn(phrase, step):
        nonlocal session
        message = await spoken(client, phrase, lang + " " + step)
        body = {"message": message, "request_id": str(uuid4()), "session_id": session}
        result = (await client.post("/agent/chat", json=body)).raise_for_status().json()
        print(
            "AudioCheck",
            lang,
            step,
            result["status"],
            result.get("planner"),
            flush=True,
        )
        require(session is None or result["session_id"] == session, "Session changed")
        session = result["session_id"]
        return result, body

    response, _ = await turn(prompts[0], "search")
    if response["status"] == "clarify":
        response, _ = await turn(prompts[1], "duration")
    slots = response.get("result", {}).get("slots", [])
    require(len(slots) >= 2, "No offers")
    preview, body = await turn(prompts[2], "choice")
    require(preview["status"] == "confirm", "Missing preview")
    proposal = preview["proposal"]
    require(proposal["tool"] == "book_appointment", "Unexpected tool")
    args = proposal["arguments"]

    def local(item, k):
        return datetime.fromisoformat(item[k]).astimezone(IST)

    start = local(args, "starts_at")
    end = local(args, "ends_at")
    print(
        "AudioCheck",
        lang,
        "proposal",
        start.isoformat(),
        "duration",
        str(end - start),
        "Rahul only",
        set(args["member_ids"]) == {RAHUL},
        "second",
        local(slots[1], "starts_at").isoformat(),
        flush=True,
    )
    require(
        set(args["member_ids"]) == {RAHUL}
        and start.date() == datetime.now(IST).date() + timedelta(days=1)
        and 12 <= start.hour < 17
        and end - start == timedelta(minutes=30)
        and all(local(args, k) == local(slots[1], k) for k in ("starts_at", "ends_at")),
        "Unexpected proposal",
    )
    # A misheard confirmation must never be treated as consent. Use the
    # same explicit phrases as the UI and report which language succeeded.
    attempts = [("English", "Approve the change.")]
    if lang == "Telugu":
        attempts = [
            ("Telugu", "మార్పును ఆమోదించు."),
            ("Telugu", "మార్పును ఆమోదించు"),
        ] + attempts
    for language, phrase in attempts:
        approval = await spoken(client, phrase, lang + " approval " + language)
        if re.fullmatch(
            r"(?:approve (?:the )?change|మార్పును ఆమోదించు|maa?rpunu aa?modinchu)[.!]?",
            approval.strip(),
            re.IGNORECASE,
        ):
            print("AudioCheck", lang, "confirmed in", language, flush=True)
            break
        print("AudioCheck", lang, "unrecognized approval, no action", flush=True)
    else:
        raise RuntimeError("Approval not recognized")
    body.update(approval=proposal)
    try:
        done = (await client.post("/agent/chat", json=body)).raise_for_status().json()
    except httpx.TransportError:
        done = (await client.post("/agent/chat", json=body)).raise_for_status().json()
    require(
        done["status"] == "completed" and done["planner"] == "approval",
        "Approval failed",
    )
    item = done["result"]
    path = "/appointments/" + str(UUID(item["id"]))
    try:
        saved = (await client.get(path)).raise_for_status().json()
        require(
            saved == item
            and not saved["cancelled"]
            and set(saved["member_ids"]) == {RAHUL}
            and saved["title"] == args["title"]
            and local(saved, "starts_at") == start
            and local(saved, "ends_at") == end,
            "Read-back mismatch",
        )
        print(
            "AudioCheck PASS",
            lang,
            "read-back",
            start.isoformat(),
            "30min Rahul",
            item["id"][:8],
            flush=True,
        )
    finally:
        (await client.delete(path)).raise_for_status()
        require(
            (await client.get(path)).raise_for_status().json()["cancelled"],
            "Cleanup failed",
        )
        print("AudioCheck PASS", lang, "cancelled", item["id"][:8], flush=True)


async def run(client, mode):
    cases = {
        "English": (
            "Schedule a meeting with Rahul tomorrow afternoon.",
            "Half an hour.",
            "Second one.",
        ),
        "Telugu": (
            "రేపు మధ్యాహ్నం రాహుల్ తో ముప్పై నిమిషాల మీటింగ్ కోసం ఖాళీ సమయాలు చూపించు.",
            "అరగంట.",
            "రెండో స్లాట్ బుక్ చెయ్యి.",
        ),
    }
    for lang, prompts in cases.items():
        if mode == "telugu" and lang == "English":
            continue
        try:
            async with asyncio.timeout(160):
                await scenario(client, lang, prompts)
        except (
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            TimeoutError,
            httpx.HTTPError,
        ) as exc:
            reason = str(exc) if type(exc) is RuntimeError else type(exc).__name__
            print("AudioCheck FAIL", lang, reason[:65], flush=True)
