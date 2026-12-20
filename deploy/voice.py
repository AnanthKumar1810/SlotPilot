"""Transcribe a short, synthetic Telugu-English WAV locally selected by the operator."""

import argparse
import os
import unicodedata
import wave
from getpass import getpass
from pathlib import Path
from uuid import UUID

import httpx


class UnclearSpeech(ValueError):
    """The provider returned no usable final transcript."""


class SpeechResponseError(ValueError):
    """Provider protocol error. Reasons never include speech or API keys."""


def parse_transcript(response):
    try:
        payload = response.json()
    except ValueError as exc:
        raise SpeechResponseError("invalid_json") from exc
    data = payload
    if isinstance(data, dict):
        if data.get("error") or data.get("success") is False:
            raise SpeechResponseError("provider_error")
        data = data.get("data", data)
    if isinstance(data, dict):
        if data.get("error") or data.get("success") is False:
            raise SpeechResponseError("provider_error")
        keys = ("transcript", "text", "transcription")
        values = [data[k] for k in keys if k in data]
        if not values:
            raise SpeechResponseError("missing_transcript_field")
        data = next((v for v in values if isinstance(v, str) and v.strip()), values[0])
    if data is None:
        raise UnclearSpeech("empty_transcript")
    if not isinstance(data, str):
        raise SpeechResponseError("invalid_transcript_type")
    # Indic text can contain join controls. Keep word boundaries when
    # normalizing invisible separators and whitespace.
    data = unicodedata.normalize("NFC", data).replace("\u200b", " ").strip("\ufeff")
    text = " ".join(data.split())
    if not text:
        raise UnclearSpeech("empty_transcript")
    if len(text) > 2000:
        raise SpeechResponseError("transcript_too_long")
    if not any(c.isalnum() for c in text):
        raise UnclearSpeech("no_words")
    if any(not c.isprintable() and c not in "\u200c\u200d" for c in text):
        raise SpeechResponseError("unexpected_control")
    return text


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
    return parse_transcript(response)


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
