# Azure Speech (free tier) setup for Daily Science

The pipeline now supports Azure Speech as its first-choice voice engine when credentials are configured. The default voice is the Yemen Arabic male neural voice `ar-YE-SalehNeural`. If Azure is unavailable or not configured, the pipeline falls back to Gemini, then Edge TTS; one final video never mixes providers.

## Configure GitHub Actions

1. Create an Azure AI Speech resource in a region that provides the Yemen Arabic neural voice.
2. In the GitHub repository, add the Speech resource key as an Actions secret named `AZURE_SPEECH_KEY`.
3. Add repository Actions variables:
   - `AZURE_SPEECH_REGION`: the resource region, for example the region slug shown in Azure.
   - `AZURE_SPEECH_VOICE`: `ar-YE-SalehNeural` (or `ar-YE-MaryamNeural`).
   - `VOICEENGINE`: `auto`.
4. Run the daily workflow once with `DRY_RUN=true` only if you add that variable temporarily; inspect the review artifact and confirm the selected voice before relying on automatic publishing.

The free F0 allowance and regional availability are subject to Microsoft's current service terms and quotas. A free allowance is not a guarantee of uninterrupted availability. The existing Gemini and Edge fallbacks remain enabled.

## Video quality gates

- Both the long video and Short must render before either is uploaded.
- The Short must contain 4–5 scenes, 60–90 words and an opening sentence of at most 8 words.
- The rendered outputs must each contain valid audio and video streams and pass a full FFmpeg decode check.
- Shorts longer than 65 seconds fail preflight, so a broken second render cannot leave a long-only day.
