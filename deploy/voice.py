"""Transcribe a short, synthetic Telugu-English WAV locally selected by the operator."""

import argparse
import os
import wave
from getpass import getpass
from pathlib import Path
from uuid import UUID

import httpx


class UnclearSpeech(ValueError):
    """The provider returned no usable final transcript."""


def transcribe(client, path, key):
    if not key or path.stat().st_size > 4_000_000:
        raise ValueError("Use an API key and a WAV file under 4 MB.")
    with wave.open(str(path), "rb") as wav:
        if not 0 < wav.getnframes() <= 30 * wav.getframerate():
            raise ValueError("Choose a clip of at most 30 seconds.")
    with path.open("rb") as audio:
        response = client.post(
            "https://api.vachana.ai/stt/v3",
            headers={"X-API-Key-ID": key},
            files={"audio_file": ("clip.wav", audio, "audio/wav")},
            data={
                "model": "prisma-v3.0",
                "language_code": "indic-auto",
                "multi_lang_codes": "te-IN,en-IN",
                "format": "transliterate",
            },
        )
    if response.is_success:
        print("Gnani provider HTTP", response.status_code, flush=True)
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError as exc:
        raise UnclearSpeech("Unreadable speech response.") from exc
    if isinstance(data, dict):
        data = data.get("data", data)
    if isinstance(data, dict):
        data = data.get("transcript") or data.get("text") or data.get("transcription")
    text = " ".join(data.split()) if isinstance(data, str) else ""
    if (
        not text
        or len(text) > 2000
        or not text.isprintable()
        or not any(c.isalnum() for c in text)
    ):
        raise UnclearSpeech("No clear speech detected. Please repeat.")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--session", type=UUID)
    args = parser.parse_args()
    with httpx.Client(timeout=50, trust_env=False, follow_redirects=False) as client:
        text = transcribe(
            client, args.wav, os.getenv("GNANI_API_KEY") or getpass("Gnani key: ")
        )
        print("Transcript", repr(text))
        if input("Type SEND to submit this exact message to your calendar: ") != "SEND":
            return
        base = httpx.URL(os.environ["BASE_URL"])
        if (
            base.scheme != "https"
            or not base.host
            or base.path != "/"
            or base.userinfo
            or base.query
            or base.fragment
        ):
            raise ValueError("Set BASE_URL to your SlotPilot HTTPS origin.")
        payload = {"message": text}
        if args.session:
            payload["session_id"] = str(args.session)
        token = os.getenv("API_TOKEN") or getpass("SlotPilot token: ")
        result = (
            client.post(
                base.join("/agent/chat"),
                headers={"Authorization": "Bearer " + token},
                json=payload,
            )
            .raise_for_status()
            .json()
        )
        print("Session", result["session_id"])
        print(result["status"], repr(result["message"]))
        if result.get("proposal"):
            print("Review before confirming", result["proposal"])


if __name__ == "__main__":
    try:
        main()
    except (
        httpx.HTTPError,
        ValueError,
        OSError,
        wave.Error,
        EOFError,
        KeyError,
    ) as exc:
        raise SystemExit(
            f"Voice request stopped ({type(exc).__name__}). Check service settings and session history before retrying."
        ) from None
