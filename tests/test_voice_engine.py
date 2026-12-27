import base64
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from voice_engine import synthesize_google_msa, DEFAULT_VOICE


class GoogleMsaSpeechTests(unittest.TestCase):
    def make_auth(self):
        return Mock(return_value=SimpleNamespace(token="temporary-token", refresh=Mock()))

    def test_uses_ar_xa_chirp3_hd_and_writes_wav(self):
        wav=b"RIFF"+b"\x00"*60
        response=Mock(status_code=200)
        response.json.return_value={"audioContent":base64.b64encode(wav).decode()}
        requester=Mock(return_value=response)
        factory=self.make_auth()
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"voice.wav"
            synthesize_google_msa("نص بالفصحى",target,service_account_json='{"type":"service_account"}',
                requester=requester,credentials_factory=factory)
            self.assertEqual(target.read_bytes(),wav)
        payload=requester.call_args.kwargs["json"]
        self.assertEqual(payload["voice"]["languageCode"],"ar-XA")
        self.assertEqual(payload["voice"]["name"],DEFAULT_VOICE)
        self.assertEqual(requester.call_args.kwargs["headers"]["Authorization"],"Bearer temporary-token")

    def test_allows_voice_override(self):
        response=Mock(status_code=200)
        response.json.return_value={"audioContent":base64.b64encode(b"RIFF"+b"\x00"*60).decode()}
        requester=Mock(return_value=response)
        with tempfile.TemporaryDirectory() as tmp:
            synthesize_google_msa("مرحبا",Path(tmp)/"x.wav",service_account_json='{"type":"service_account"}',
                voice="ar-XA-Chirp3-HD-Charon",requester=requester,credentials_factory=self.make_auth())
        self.assertEqual(requester.call_args.kwargs["json"]["voice"]["name"],"ar-XA-Chirp3-HD-Charon")

    def test_rejects_missing_credentials(self):
        with patch.dict("os.environ",{},clear=True):
            with self.assertRaisesRegex(RuntimeError,"GOOGLE_TTS_SERVICE_ACCOUNT"):
                synthesize_google_msa("test","/tmp/no.wav",service_account_json="")

    def test_rejects_http_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError,"HTTP 403"):
                synthesize_google_msa("test",Path(tmp)/"x.wav",service_account_json='{"type":"service_account"}',
                    requester=Mock(return_value=Mock(status_code=403)),credentials_factory=self.make_auth())

    def test_rejects_invalid_audio(self):
        response=Mock(status_code=200)
        response.json.return_value={"audioContent":base64.b64encode(b"not wav").decode()}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"invalid LINEAR16 WAV"):
                synthesize_google_msa("test",Path(tmp)/"x.wav",service_account_json='{"type":"service_account"}',
                    requester=Mock(return_value=response),credentials_factory=self.make_auth())


if __name__=="__main__":
    unittest.main()
