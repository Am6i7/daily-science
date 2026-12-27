"""Azure Speech REST client for the Daily Science video pipeline."""
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import os
import requests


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
        # Do not echo request headers or credential material into logs.
        raise RuntimeError(f"Azure Speech HTTP {response.status_code}")
    audio = response.content
    if not audio.startswith(b"RIFF") or len(audio) < 44:
        raise ValueError("Azure Speech returned an invalid WAV payload")
    Path(output_path).write_bytes(audio)
    return Path(output_path)
