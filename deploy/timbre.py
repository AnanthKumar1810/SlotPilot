"""Bounded synthesis of a short assistant reply through Gnani Timbre."""

import io
import wave
from uuid import uuid4

import httpx


def validate_audio(data):
    with wave.open(io.BytesIO(data), "rb") as clip:
        frames = clip.getnframes()
        if not (
            clip.getnchannels() == 1
            and clip.getsampwidth() == 2
            and 0 < frames <= 60 * clip.getframerate()
            and len(clip.readframes(frames)) == frames * 2
        ):
            raise ValueError("Invalid speech audio")


async def synthesize(text, key):
    payload = {
        "text": text,
        "model": "timbre-v3.0",
        "voice": "Shivani",
        "audio_config": {
            "sample_rate": 48000,
            "encoding": "linear_pcm",
            "num_channels": 1,
            "sample_width": 2,
            "container": "wav",
        },
    }
    headers = {"X-API-Key-ID": key, "X-API-Request-ID": str(uuid4())}
    async with (
        httpx.AsyncClient(timeout=15, trust_env=False) as client,
        client.stream(
            "POST",
            "https://api.vachana.ai/api/v1/tts/inference",
            headers=headers,
            json=payload,
        ) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        async for chunk in response.aiter_bytes():
            if len(data) + len(chunk) > 6000000:
                raise ValueError("Oversized speech audio")
            data.extend(chunk)
    validate_audio(data)
    return bytes(data)
