import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from voice_engine import synthesize_azure


class AzureSpeechTests(unittest.TestCase):
    def test_writes_one_riff_wav_and_escapes_arabic_text(self):
        payload = b"RIFF" + (b"\x00" * 60)
        response = Mock(status_code=200, content=payload)
        requester = Mock(return_value=response)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "voice.wav"
            synthesize_azure(
                'قال: "مرحباً" & أهلاً',
                target,
                api_key="test-secret",
                region="uaenorth",
                voice="ar-YE-SalehNeural",
                requester=requester,
            )
            self.assertEqual(target.read_bytes(), payload)
        args, kwargs = requester.call_args
        self.assertIn("uaenorth.tts.speech.microsoft.com", args[0])
        self.assertEqual(kwargs["headers"]["Ocp-Apim-Subscription-Key"], "test-secret")
        self.assertIn("&amp;", kwargs["data"].decode("utf-8"))
        self.assertIn("ar-YE-SalehNeural", kwargs["data"].decode("utf-8"))

    def test_rejects_missing_credentials(self):
        with self.assertRaisesRegex(RuntimeError, "AZURE_SPEECH_KEY"):
            synthesize_azure("hello", "/tmp/unused.wav", api_key="", region="")

    def test_rejects_http_errors_without_leaking_request_headers(self):
        requester = Mock(return_value=Mock(status_code=401, content=b""))
        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            synthesize_azure("hello", "/tmp/unused.wav", api_key="secret", region="eastus", requester=requester)

    def test_rejects_non_wav_response(self):
        requester = Mock(return_value=Mock(status_code=200, content=b"not audio"))
        with self.assertRaisesRegex(ValueError, "invalid WAV"):
            synthesize_azure("hello", "/tmp/unused.wav", api_key="secret", region="eastus", requester=requester)


if __name__ == "__main__":
    unittest.main()
