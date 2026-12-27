"""Google Cloud Chirp 3 HD Arabic MSA TTS adapter."""
import base64
import io
import json
import os
import re
from pathlib import Path
import wave
from xml.sax.saxutils import escape, quoteattr

import requests
from google.oauth2 import service_account
from google.auth.transport.requests import Request

DEFAULT_LANGUAGE = "ar-XA"  # Official Google locale for Modern Standard Arabic.
DEFAULT_VOICE = "ar-XA-Chirp3-HD-Orus"  # Male voice.
MAX_REQUEST_BYTES = 4500  # Keep a safety margin below Cloud TTS's 5,000-byte hard limit.


def split_text_utf8(text, max_bytes=MAX_REQUEST_BYTES):
    """Split long narration at sentence/word boundaries within the Cloud TTS byte limit."""
    text = str(text).strip()
    if not text:
        raise ValueError("Google Cloud TTS text must not be empty")
    if not 1 <= int(max_bytes) <= 5000:
        raise ValueError("max_bytes must be between 1 and 5000")

    sentences = [part.strip() for part in re.split(r"(?<=[.!?؟؛])\s+|\n+", text) if part.strip()]
    chunks = []
    current = ""

    def append_piece(piece):
        nonlocal current
        candidate = piece if not current else current + " " + piece
        if len(candidate.encode("utf-8")) <= max_bytes:
            current = candidate
            return
        if current:
            chunks.append(current)
            current = ""
        if len(piece.encode("utf-8")) <= max_bytes:
            current = piece
            return
        # A single unusually long token is split by Unicode code point as a last resort.
        for char in piece:
            candidate = char if not current else current + char
            if len(candidate.encode("utf-8")) <= max_bytes:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = char

    for sentence in sentences:
        if len(sentence.encode("utf-8")) <= max_bytes:
            append_piece(sentence)
        else:
            for word in sentence.split():
                append_piece(word)
    if current:
        chunks.append(current)
    return chunks


def _read_linear16_wav(audio):
    if not isinstance(audio, (bytes, bytearray)) or not audio.startswith(b"RIFF") or len(audio) < 44:
        raise ValueError("Google Cloud TTS returned an invalid LINEAR16 WAV")
    try:
        with wave.open(io.BytesIO(audio), "rb") as source:
            params = source.getparams()
            frames = source.readframes(params.nframes)
    except (wave.Error, EOFError, OSError) as exc:
        raise ValueError("Google Cloud TTS returned an invalid LINEAR16 WAV") from exc
    if params.nframes <= 0 or not frames:
        raise ValueError("Google Cloud TTS returned an empty WAV")
    if params.comptype != "NONE":
        raise ValueError("Google Cloud TTS WAV is not uncompressed PCM")
    return params, frames


def _join_linear16_wavs(parts):
    parsed = [_read_linear16_wav(part) for part in parts]
    first = parsed[0][0]
    signature = (first.nchannels, first.sampwidth, first.framerate, first.comptype)
    for params, _ in parsed[1:]:
        if (params.nchannels, params.sampwidth, params.framerate, params.comptype) != signature:
            raise ValueError("Google Cloud TTS returned incompatible WAV chunks")
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(first.nchannels)
        target.setsampwidth(first.sampwidth)
        target.setframerate(first.framerate)
        target.setcomptype(first.comptype, first.compname)
        target.writeframes(b"".join(frames for _, frames in parsed))
    return output.getvalue()


def synthesize_google_msa(text, output_path, *, service_account_json=None,
                          voice=None, requester=None, credentials_factory=None, request_factory=None):
    """Generate one continuous Modern Standard Arabic WAV, chunking long text safely."""
    chunks = split_text_utf8(text)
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
    send = requester or requests.post
    audio_parts = []
    for chunk in chunks:
        payload = {
            "input": {"text": chunk},
            "voice": {"languageCode": DEFAULT_LANGUAGE, "name": voice_name},
            "audioConfig": {"audioEncoding": "LINEAR16", "speakingRate": 1.0, "pitch": 0.0},
        }
        response = send(
            "https://texttospeech.googleapis.com/v1/text:synthesize",
            json=payload,
            headers={"Authorization": f"Bearer {credentials.token}", "Content-Type": "application/json"},
            timeout=(15, 180),
        )
        if response.status_code != 200:
            raise RuntimeError(f"Google Cloud TTS HTTP {response.status_code}")
        try:
            audio_parts.append(base64.b64decode(response.json()["audioContent"], validate=True))
        except Exception as exc:
            raise ValueError("Google Cloud TTS returned invalid audio content") from exc

    # Validate every returned chunk before writing any output.
    for part in audio_parts:
        _read_linear16_wav(part)
    audio = audio_parts[0] if len(audio_parts) == 1 else _join_linear16_wavs(audio_parts)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(audio)
    return target


# Legacy Azure helper retained for backwards compatibility only; not selected by the daily pipeline.
def synthesize_azure(text, output_path, *, api_key=None, region=None, voice=None, requester=None):
    """Synthesize one continuous Arabic narration WAV with a single Azure voice."""
    api_key = api_key or os.environ.get("AZURE_SPEECH_KEY")
    region = region or os.environ.get("AZURE_SPEECH_REGION")
    voice = voice or os.environ.get("AZURE_SPEECH_VOICE") or "ar-YE-SalehNeural"
    if not api_key or not region:
        raise RuntimeError("Azure Speech requires AZURE_SPEECH_KEY and AZURE_SPEECH_REGION")

    xml = (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
        'xml:lang="ar-YE"><voice name=' + quoteattr(voice) + '>'
        + escape(str(text)) + '</voice></speak>'
    )
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": api_key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
        "User-Agent": "DailyScienceVideoPipeline",
    }
    send = requester or requests.post
    response = send(url, data=xml.encode("utf-8"), headers=headers, timeout=(15, 120))
    if response.status_code != 200:
        raise RuntimeError(f"Azure Speech HTTP {response.status_code}")
    audio = response.content
    _read_linear16_wav(audio)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(audio)
    return target
