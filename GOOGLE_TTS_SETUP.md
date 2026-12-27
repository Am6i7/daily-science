# Daily Science — Google Cloud Arabic voice setup

The daily pipeline uses Google Cloud Text-to-Speech **Chirp 3 HD** with the documented Modern Standard Arabic locale `ar-XA`. The default voice is `ar-XA-Chirp3-HD-Orus` (male). This is generic MSA, not a Yemen-specific dialect voice.

## One-time Google Cloud setup

1. Create or select a Google Cloud project and enable the Cloud Text-to-Speech API.
2. Enable billing. The pricing page currently lists up to 1,000,000 Chirp 3 HD characters in the free usage tier; billing still needs to be enabled, and usage beyond the free allowance can be charged.
3. Create a service account with only the permissions needed to call Cloud Text-to-Speech.
4. Store the complete service-account JSON as the GitHub Actions secret `GOOGLE_TTS_SERVICE_ACCOUNT`. Never commit the key to this repository.
5. Optionally set repository variable `GOOGLE_TTS_VOICE` to another supported `ar-XA-Chirp3-HD-...` voice.
6. Leave `VOICEENGINE` unset or set it to `google`.

## Long narration and fallback behavior

Google deprecated the Long Audio Synthesis endpoint on November 25, 2026 and scheduled its shutdown for January 28, 2027. The supported migration path is client-side chunking. Cloud Text-to-Speech limits synchronous request content to 5,000 bytes. The adapter splits longer narration at sentence/word boundaries and keeps each request at or below 4,500 UTF-8 bytes, then joins the returned LINEAR16 WAV audio. A failed Google request falls back to Gemini TTS and then Edge TTS; one finished video does not mix providers.

## Quality review

The locale and voice family are documented by Google, but no voice can be called objectively best without listening to the actual generated sample. Review the first output for pronunciation of scientific names, numbers, hamza, tanween, pauses, and pacing before unattended publication.

Official references:
- [Supported voices and languages](https://docs.cloud.google.com/text-to-speech/docs/list-voices-and-types)
- [Cloud Text-to-Speech quotas and limits](https://docs.cloud.google.com/text-to-speech/quotas)
- [Cloud Text-to-Speech pricing](https://cloud.google.com/text-to-speech/pricing)
