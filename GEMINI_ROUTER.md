# Gemini router and quota accounting

Daily Science sends text generation, JSON generation and image/clip analysis through gemini_router.py. Image generation and text-to-speech remain separate paths in main.py.

## Approved model allowlist

The router only attempts these four IDs, in this order unless GEMINIMODEL selects another approved first choice:

- gemini-helium
- gemini-4-hydrogen
- gemini-3.8-flash
- gemini-3.5-flash-lite

Runtime model discovery cannot silently add another text model. An unapproved GEMINIMODEL value is ignored and the first approved model is used instead.

## Local safety ceilings

The default local ceilings per model are **5 requests/minute, 250,000 estimated input tokens/minute and 20 requests per Pacific calendar day**.

These are conservative client-side limits, not a claim about Google's actual live quota for a project. Google AI Studio remains the source of truth for the project's real limits and temporary service capacity.

Global environment overrides:

| Variable | Default |
|---|---:|
| GEMINI_RPM | 5 |
| GEMINI_TPM | 250000 |
| GEMINI_RPD | 20 |
| GEMINI_TRANSIENT_RETRIES | 2 |

Per-model overrides use the suffix after gemini-:

- GEMINI_HELIUM_RPM, GEMINI_HELIUM_TPM, GEMINI_HELIUM_RPD
- GEMINI_4_HYDROGEN_RPM, GEMINI_4_HYDROGEN_TPM, GEMINI_4_HYDROGEN_RPD
- GEMINI_3_8_FLASH_RPM, GEMINI_3_8_FLASH_TPM, GEMINI_3_8_FLASH_RPD
- GEMINI_3_5_FLASH_LITE_RPM, GEMINI_3_5_FLASH_LITE_TPM, GEMINI_3_5_FLASH_LITE_RPD

If a per-model variable is absent, its value inherits the global override; if that is also absent, the default applies.

## Persistence and reports

- SQLite state: .state/gemini_usage.sqlite3
- Quota-day boundary: America/Los_Angeles midnight, including daylight-saving transitions.
- End-of-run report: gemini_usage_report.json.
- daily.yml restores the SQLite file from GitHub Actions cache before production and saves it after the run, including failed runs. Caches are best-effort persistence; check the Actions artifact/report if a cache has expired or been evicted.

The report records attempted, successful and failed requests plus estimated or provider-reported prompt tokens by model. Failed requests count against local RPM/RPD because the provider may have received them.

## Retry behavior

- 500/502/503/504 and network timeouts: bounded exponential retries, then rotate to the next approved model.
- 429 / resource exhausted: rotate immediately; do not blindly repeat the same throttled request.
- 404 / model not found: mark that model unavailable for the current router instance and rotate.
- 401/403 and invalid request errors: fail fast with a useful diagnostic instead of burning every model's quota.

This router is not a quota guarantee. Google can apply additional limits and can temporarily return service-capacity errors even below a project's published quota.
