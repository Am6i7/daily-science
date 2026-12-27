# Daily Science — Modern Standard Arabic voice setup

The pipeline now defaults to Google Cloud Text-to-Speech Chirp 3 HD using Google's explicitly documented Modern Standard Arabic locale `ar-XA`. The default voice is male `ar-XA-Chirp3-HD-Orus`. The pipeline no longer selects a Yemen, Egypt, Saudi Arabia, or other country-specific voice as its default.

## One-time Google Cloud setup
1. Create/select a Google Cloud project and enable the Cloud Text-to-Speech API.
2. Enable billing. Google's current pricing page lists a monthly free allowance of 1,000,000 characters for Chirp 3 HD; usage above that is billed at the published rate. The free allowance is not a guarantee that the project can run without billing enabled.
3. Create a service account with only the permissions needed to call Cloud Text-to-Speech.
4. Save the complete service-account JSON as the GitHub Actions secret `GOOGLE_TTS_SERVICE_ACCOUNT`. Never commit this key to the repository.
5. Optionally set repository variable `GOOGLE_TTS_VOICE` to another supported `ar-XA-Chirp3-HD-...` voice. Default: `ar-XA-Chirp3-HD-Orus`.
6. Leave `VOICEENGINE` unset or set it to `google`.

If Google Cloud is unavailable, the pipeline falls back to Gemini and then Edge TTS. Each finished video uses one voice provider throughout.

## Quality note
The locale and voice family are documented by Google, but a voice cannot be declared objectively best without listening to the exact generated sample. Review the first output for pronunciation of scientific names, numbers, hamza, tanween, pauses and pacing before unattended publication.
