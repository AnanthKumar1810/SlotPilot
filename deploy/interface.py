"""Same-origin reviewer workspace and optional authenticated voice input."""

import asyncio
import os
import re
import tempfile
import wave
from pathlib import Path

import httpx
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import guest
from .timbre import synthesize
from .voice import SpeechResponseError, UnclearSpeech, transcribe

WEB = Path(__file__).parent / "web"
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; worker-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self'; media-src blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
}


# Vosk uses dynamic code generation in its isolated decoder worker.
DECODER_HEADERS = HEADERS | {
    "Content-Security-Policy": (
        "default-src 'none'; script-src blob: 'unsafe-eval'; worker-src blob:; "
        "connect-src https://cdn.jsdelivr.net/npm/vosk-browser@0.0.8/dist/vosk.js "
        "https://ccoreilly.github.io/vosk-browser/models/; frame-ancestors 'none'"
    )
}


async def decoder(request: Request):
    return FileResponse(WEB / "decoder.js", headers=DECODER_HEADERS)


async def offline_voice(request: Request):
    headers = DECODER_HEADERS | {
        "Content-Security-Policy": (
            "default-src 'none'; script-src blob:; connect-src https://cdn.jsdelivr.net/npm/mespeak@2.0.2/; frame-ancestors 'none'"
        )
    }
    return FileResponse(WEB / "offline-voice.js", headers=headers)


async def home(request: Request):
    return FileResponse(WEB / "index.html", headers=HEADERS)


def speech(data, key):
    with (
        tempfile.TemporaryDirectory() as directory,
        httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client,
    ):
        path = Path(directory) / "clip.wav"
        path.write_bytes(data)
        return transcribe(client, path, key)


async def voice_access(request: Request):
    auth = request.headers.getlist("authorization")
    if len(auth) != 1:
        return JSONResponse({}, 401)
    if auth[0].startswith("Bearer " + guest.PREFIX):
        g = guest.access(
            request, "voice" if request.url.path.endswith("/voice") else "speak"
        )
        if isinstance(g, JSONResponse):
            return g
        if request.url.path.endswith("/voice"):
            request.state.voice_guest = g
        return os.getenv("GNANI_API_KEY") or JSONResponse({}, 503)
    try:
        result = await request.app.state.client.get(
            "http://127.0.0.1:8000/appointments?limit=1",
            headers={"Authorization": auth[0]},
        )
    except httpx.HTTPError:
        return JSONResponse({}, 502)
    if result.status_code != 200:
        return JSONResponse({}, 401)
    key = os.getenv("GNANI_API_KEY")
    if not key:
        return JSONResponse({}, 503)
    return key


async def speak(request: Request):
    key = await voice_access(request)
    if isinstance(key, Response):
        return key
    if request.headers.get("content-type", "").split(";")[0] != "text/plain":
        return JSONResponse({}, 415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 1800:
            return JSONResponse({}, 413)
        data.extend(chunk)
    try:
        text = data.decode().strip()
    except UnicodeError:
        return JSONResponse({}, 400)
    # Telugu uses join controls after a virama. Strip only these shaping
    # marks for speech, retaining the original length and control checks.
    if not 1 <= len(text) <= 450:
        return JSONResponse({}, 400)
    text = re.sub(r"(?<=\u0c4d)[\u200c\u200d](?=[\u0c15-\u0c39])", "", text)
    if not text.isprintable():
        return JSONResponse({}, 400)
    try:
        async with asyncio.timeout(18), guest.synthesis_lane:
            audio = await synthesize(text, key)
    except httpx.HTTPStatusError as exc:
        print("Timbre provider HTTP", exc.response.status_code, flush=True)
        return JSONResponse({}, 502)
    except (TimeoutError, httpx.HTTPError, ValueError, EOFError, wave.Error) as exc:
        print("Timbre response issue", type(exc).__name__, flush=True)
        return JSONResponse({}, 502)
    return Response(audio, media_type="audio/wav", headers=HEADERS)


async def voice(request: Request):
    # Reserve before doing work so concurrent requests cannot overdraw.
    # Failed attempts still count against the shared provider safety budget.
    success = False
    try:
        response = await transcribe_clip(request)
        success = response.status_code == 200
        return response
    finally:
        g = getattr(request.state, "voice_guest", None)
        if g is not None and not success:
            g.remaining["voice"] += 1


async def transcribe_clip(request: Request):
    key = await voice_access(request)
    if isinstance(key, Response):
        return key
    if request.headers.get("content-type") != "audio/wav":
        return JSONResponse({}, 415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4_000_000:
            return JSONResponse({}, 413)
        data.extend(chunk)
    try:
        async with asyncio.timeout(24), guest.speech_lane:
            text = await asyncio.to_thread(speech, data, key)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        print("Gnani provider HTTP", code, flush=True)
        return (
            JSONResponse({"code": "provider_limit"}, 429)
            if code == 429
            else JSONResponse({}, 502)
        )
    except (TimeoutError, httpx.HTTPError) as exc:
        print("Gnani transport", type(exc).__name__, flush=True)
        return JSONResponse({}, 502)
    except SpeechResponseError as exc:
        print("Voice response issue", str(exc), len(data), "bytes", flush=True)
        return JSONResponse(
            {"code": "speech_response", "detail": "Transcription unavailable."}, 502
        )
    except UnclearSpeech as exc:
        print("Voice unclear", str(exc), len(data), "bytes", flush=True)
        return JSONResponse({"code": "unclear_speech", "detail": "Please repeat."}, 422)
    except OSError:
        print("Voice storage unavailable", flush=True)
        return JSONResponse({"code": "speech_storage"}, 503)
    except (ValueError, wave.Error, EOFError, KeyError) as exc:
        print("Voice format issue", type(exc).__name__, flush=True)
        return JSONResponse(
            {"code": "invalid_clip", "detail": "Check your recording."}, 422
        )
    return JSONResponse({"text": text}, headers=HEADERS)


routes = [
    Route("/review/guest", guest.create, methods=["POST"]),
    Route("/review/guest/memory", guest.manage_memory, methods=["POST"]),
    Route("/review/guest/calendar", guest.calendar),
    Route("/review/guest/chat", guest.chat, methods=["POST"]),
    Route("/", home),
    Route("/assets/decoder.js", decoder),
    Route("/assets/offline-voice.js", offline_voice),
    Route("/review/speak", speak, methods=["POST"]),
    Route("/review/voice", voice, methods=["POST"]),
    Mount("/assets", app=StaticFiles(directory=WEB)),
]
