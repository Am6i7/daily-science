import base64
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from voice_engine import (
    DEFAULT_VOICE,
    split_text_utf8,
    synthesize_azure,
    synthesize_google_msa,
)


def wav_bytes(frames=24):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(24000)
        output.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


class GoogleMsaSpeechTests(unittest.TestCase):
    def make_auth(self):
        return Mock(return_value=SimpleNamespace(token="temporary-token", refresh=Mock()))

    def response(self, audio=None, status=200):
        result = Mock(status_code=status)
        if audio is not None:
            result.json.return_value = {"audioContent": base64.b64encode(audio).decode()}
        return result

    def test_uses_ar_xa_chirp3_hd_and_writes_wav(self):
        wav = wav_bytes()
        requester = Mock(return_value=self.response(wav))
        factory = self.make_auth()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "voice.wav"
            synthesize_google_msa(
                "نص بالفصحى", target, service_account_json='{"type":"service_account"}',
                requester=requester, credentials_factory=factory,
            )
            self.assertEqual(target.read_bytes(), wav)
        payload = requester.call_args.kwargs["json"]
        self.assertEqual(payload["voice"]["languageCode"], "ar-XA")
        self.assertEqual(payload["voice"]["name"], DEFAULT_VOICE)
        self.assertEqual(requester.call_args.kwargs["headers"]["Authorization"], "Bearer temporary-token")

    def test_allows_voice_override(self):
        requester = Mock(return_value=self.response(wav_bytes()))
        with tempfile.TemporaryDirectory() as tmp:
            synthesize_google_msa(
                "مرحبا", Path(tmp) / "x.wav", service_account_json='{"type":"service_account"}',
                voice="ar-XA-Chirp3-HD-Charon", requester=requester,
                credentials_factory=self.make_auth(),
            )
        self.assertEqual(requester.call_args.kwargs["json"]["voice"]["name"], "ar-XA-Chirp3-HD-Charon")

    def test_splits_long_utf8_text_below_cloud_tts_limit(self):
        text = "معلومة علمية مدهشة. " * 900
        chunks = split_text_utf8(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk.encode("utf-8")) <= 4500 for chunk in chunks))
        self.assertTrue(all(chunk.strip() for chunk in chunks))

    def test_synthesizes_and_joins_multiple_chunks(self):
        audio = wav_bytes(frames=12)
        text = "معلومة علمية مدهشة. " * 900
        requester = Mock(side_effect=[self.response(audio) for _ in range(len(split_text_utf8(text)))])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "long.wav"
            synthesize_google_msa(
                text, target, service_account_json='{"type":"service_account"}',
                requester=requester, credentials_factory=self.make_auth(),
            )
            with wave.open(str(target), "rb") as result:
                self.assertEqual(result.getnframes(), 12 * requester.call_count)
        self.assertGreater(requester.call_count, 1)
        for call in requester.call_args_list:
            self.assertLessEqual(len(call.kwargs["json"]["input"]["text"].encode("utf-8")), 4500)

    def test_rejects_missing_credentials(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "GOOGLE_TTS_SERVICE_ACCOUNT"):
                synthesize_google_msa("test", "/tmp/no.wav", service_account_json="")

    def test_rejects_http_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
                synthesize_google_msa(
                    "test", Path(tmp) / "x.wav", service_account_json='{"type":"service_account"}',
                    requester=Mock(return_value=self.response(status=403)),
                    credentials_factory=self.make_auth(),
                )

    def test_rejects_invalid_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "invalid LINEAR16 WAV"):
                synthesize_google_msa(
                    "test", Path(tmp) / "x.wav", service_account_json='{"type":"service_account"}',
                    requester=Mock(return_value=self.response(b"RIFF" + b"\x00" * 60)),
                    credentials_factory=self.make_auth(),
                )


class LegacyAzureHelperTests(unittest.TestCase):
    def test_escapes_ssml_and_writes_valid_wav(self):
        requester = Mock(return_value=SimpleNamespace(status_code=200, content=wav_bytes()))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "azure.wav"
            synthesize_azure(
                "نص & اختبار", target, api_key="test-key", region="eastus",
                requester=requester,
            )
            self.assertEqual(target.read_bytes(), wav_bytes())
        self.assertIn("نص &amp; اختبار", requester.call_args.kwargs["data"].decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
