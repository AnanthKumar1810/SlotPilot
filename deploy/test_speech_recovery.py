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
