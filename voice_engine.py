"""Google Cloud Chirp 3 HD Arabic MSA TTS adapter."""
import base64
import json
import os
from pathlib import Path
import requests
from google.oauth2 import service_account
from google.auth.transport.requests import Request

DEFAULT_LANGUAGE = "ar-XA"  # Official Google locale for Modern Standard Arabic.
DEFAULT_VOICE = "ar-XA-Chirp3-HD-Orus"  # Male voice.


def synthesize_google_msa(text, output_path, *, service_account_json=None,
                          voice=None, requester=None, credentials_factory=None, request_factory=None):
    """Generate one continuous Modern Standard Arabic WAV using Chirp 3 HD."""
    raw_credentials = service_account_json or os.environ.get("GOOGLE_TTS_SERVICE_ACCOUNT")
    if not raw_credentials:
        raise RuntimeError("GOOGLE_TTS_SERVICE_ACCOUNT is not configured")
    try:
        info = json.loads(raw_credentials)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("GOOGLE_TTS_SERVICE_ACCOUNT must contain valid service-account JSON") from exc
    factory = credentials_factory or service_account.Credentials.from_service_account_info
    credentials = factory(info, scopes=["https://www.googleapis.com/auth/cloud-platform"])
    credentials.refresh((request_factory or Request)())
    if not credentials.token:
        raise RuntimeError("Google Cloud authentication returned no access token")
    voice_name = voice or os.environ.get("GOOGLE_TTS_VOICE") or DEFAULT_VOICE
    payload = {
        "input": {"text": str(text)},
        "voice": {"languageCode": DEFAULT_LANGUAGE, "name": voice_name},
        "audioConfig": {"audioEncoding": "LINEAR16", "speakingRate": 1.0, "pitch": 0.0},
    }
    response = (requester or requests.post)(
        "https://texttospeech.googleapis.com/v1/text:synthesize",
        json=payload,
        headers={"Authorization": f"Bearer {credentials.token}", "Content-Type": "application/json"},
        timeout=(15, 180),
    )
    if response.status_code != 200:
        raise RuntimeError(f"Google Cloud TTS HTTP {response.status_code}")
    try:
        audio = base64.b64decode(response.json()["audioContent"], validate=True)
    except Exception as exc:
        raise ValueError("Google Cloud TTS returned invalid audio content") from exc
    if not audio.startswith(b"RIFF") or len(audio) < 44:
        raise ValueError("Google Cloud TTS returned an invalid LINEAR16 WAV")
    target = Path(output_path)
    target.write_bytes(audio)
    return target
