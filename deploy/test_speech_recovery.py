import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock

from deploy.voice import UnclearSpeech, transcribe


class SpeechRecovery(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "voice.wav"
        with wave.open(str(self.path), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(bytes(32000))
        self.client = Mock()

    def test_empty_provider_responses(self):
        for value in ["", "  ", None, "…", "!!"]:
            self.client.post.return_value.json.return_value = {
                "data": {"transcript": value}
            }
            with self.assertRaises(UnclearSpeech):
                transcribe(self.client, self.path, "fake")

    def test_multiline(self):
        self.client.post.return_value.json.return_value = {
            "data": {"transcript": "Approve\nit. "}
        }
        self.assertEqual(transcribe(self.client, self.path, "fake"), "Approve it.")

    def test_reason_codes_without_content(self):
        from deploy.voice import SpeechResponseError, parse_transcript

        response = Mock()
        for payload, reason in [
            ({"data": {"speaker": "private"}}, "missing_transcript_field"),
            ({"error": "private", "text": "yes"}, "provider_error"),
            ({"transcript": "yes\x00private"}, "unexpected_control"),
            ({"text": ["private"]}, "invalid_transcript_type"),
            ({"text": "x" * 2001}, "transcript_too_long"),
        ]:
            response.json.return_value = payload
            with self.assertRaisesRegex(SpeechResponseError, "^" + reason + "$"):
                parse_transcript(response)
        response.json.side_effect = ValueError("private")
        with self.assertRaisesRegex(SpeechResponseError, "^invalid_json$"):
            parse_transcript(response)

    def test_telugu_joiners_and_spacing(self):
        from deploy.voice import parse_transcript

        response = Mock()
        response.json.return_value = {
            "data": {"transcription": "\ufeffరేపు\u200bమీటింగ్\u200c పెట్టు\n"}
        }
        self.assertEqual(parse_transcript(response), "రేపు మీటింగ్\u200c పెట్టు")

    def test_gateway_distinguishes_empty_speech_from_protocol_errors(self):
        from unittest.mock import patch

        from starlette.applications import Starlette
        from starlette.testclient import TestClient

        from deploy import interface
        from deploy.voice import SpeechResponseError

        app = Starlette(routes=interface.routes)
        with (
            TestClient(app) as client,
            patch.object(interface, "voice_access", return_value="fake"),
            patch.object(interface, "speech") as stt,
        ):
            for err, status, code in [
                (UnclearSpeech("empty_transcript"), 422, "unclear_speech"),
                (SpeechResponseError("invalid_json"), 502, "speech_response"),
                (wave.Error("bad"), 422, "invalid_clip"),
            ]:
                stt.side_effect = err
                r = client.post(
                    "/review/voice",
                    headers={"Content-Type": "audio/wav"},
                    content=b"test",
                )
                self.assertEqual((r.status_code, r.json()["code"]), (status, code))
