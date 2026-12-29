"""Trusted scientific-source structure and live URL checks.

The live check confirms that a cited page is reachable on an approved publisher
domain. It does not prove that the page supports every sentence in the script.
"""
from __future__ import annotations

from urllib.parse import urlparse

import requests


TRUSTED_SOURCE_DOMAINS = (
    "nasa.gov", "esa.int", "noaa.gov", "usgs.gov", "who.int", "nih.gov",
    "ncbi.nlm.nih.gov", "nature.com", "science.org", "britannica.com", "si.edu",
    "nationalacademies.org", "royalsocietypublishing.org", "cern.ch",
    "nationalgeographic.com", "sciencedirect.com", "pnas.org", "aps.org",
    "ieee.org", "sciencemag.org",
)


def trusted_source_domain(hostname: str) -> str | None:
    host = (hostname or "").lower().rstrip(".")
    for domain in TRUSTED_SOURCE_DOMAINS:
        if host == domain or host.endswith("." + domain):
            return domain
    return None


def validate_source_records(sources: object) -> list[str]:
    """Validate citation structure, HTTPS URLs, approved publishers and diversity."""
    errors: list[str] = []
    if not isinstance(sources, list) or not 2 <= len(sources) <= 4:
        return ["يلزم إدراج مصدرين إلى أربعة مصادر علمية موثوقة"]

    distinct_domains: set[str] = set()
    for index, source in enumerate(sources, 1):
        if not isinstance(source, dict):
            errors.append(f"المصدر {index} يجب أن يحتوي العنوان والرابط والادعاء المدعوم")
            continue
        title = str(source.get("title") or "").strip()
        url = str(source.get("url") or "").strip()
        supports = str(source.get("supports") or "").strip()
        if not title:
            errors.append(f"عنوان المصدر {index} مفقود")
        if len(supports.split()) < 6:
            errors.append(f"المصدر {index} لا يحدد الادعاء العلمي الذي يدعمه بوضوح")
        try:
            parsed = urlparse(url)
            hostname = (parsed.hostname or "").lower()
        except ValueError:
            parsed, hostname = None, ""
        if not parsed or parsed.scheme != "https" or not hostname:
            errors.append(f"رابط المصدر {index} يجب أن يكون رابط HTTPS صالحًا")
            continue
        trusted_domain = trusted_source_domain(hostname)
        if not trusted_domain:
            errors.append(f"نطاق المصدر {index} غير موجود في قائمة الناشرين العلميّين المعتمدين: {hostname}")
        else:
            distinct_domains.add(trusted_domain)
    if len(distinct_domains) < 2:
        errors.append("يجب أن تأتي المصادر من نطاقين علميين موثوقين مختلفين على الأقل")
    return errors


def verify_source_urls(sources: object, timeout: int = 12) -> tuple[list[str], list[dict[str, object]]]:
    """Verify approved source URLs using ordinary browser headers.

    Some publishers block clearly automated User-Agent strings with HTTP 403.
    Retry those responses once with a second mainstream browser identity. A
    persistent 403 remains a hard failure; it is recorded so the next draft can
    replace that URL instead of repeatedly generating the same inaccessible link.
    """
    errors = validate_source_records(sources)
    checked: list[dict[str, object]] = []
    if errors:
        return errors, checked

    user_agents = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:128.0) "
        "Gecko/20100101 Firefox/128.0",
    )
    common_headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,ar;q=0.7",
        "Cache-Control": "no-cache",
        "Upgrade-Insecure-Requests": "1",
    }

    for index, source in enumerate(sources, 1):
        url = str(source["url"]).strip()
        original = urlparse(url)
        original_domain = trusted_source_domain(original.hostname or "")
        attempts: list[dict[str, object]] = []
        response = None
        request_error: requests.RequestException | None = None

        for user_agent in user_agents:
            headers = {**common_headers, "User-Agent": user_agent}
            try:
                response = requests.get(
                    url,
                    headers=headers,
                    timeout=timeout,
                    allow_redirects=True,
                )
                status_attempt = int(getattr(response, "status_code", 0) or 0)
                attempts.append({
                    "status": status_attempt,
                    "userAgent": "Chrome" if "Chrome/" in user_agent else "Firefox",
                })
                if status_attempt != 403:
                    break
            except requests.RequestException as exc:
                request_error = exc
                attempts.append({
                    "status": None,
                    "error": type(exc).__name__,
                    "userAgent": "Chrome" if "Chrome/" in user_agent else "Firefox",
                })

        if response is None:
            message = type(request_error).__name__ if request_error else "RequestError"
            checked.append({
                "title": str(source["title"]),
                "url": url,
                "finalUrl": url,
                "status": None,
                "trustedDomain": original_domain,
                "verified": False,
                "verificationStatus": "request_error",
                "attempts": attempts,
            })
            errors.append(f"تعذّر فتح المصدر {index} ({url}): {message}")
            continue

        final_url = str(getattr(response, "url", url) or url)
        final = urlparse(final_url)
        final_domain = trusted_source_domain(final.hostname or "")
        status = int(getattr(response, "status_code", 0) or 0)

        record: dict[str, object] = {
            "title": str(source["title"]),
            "url": url,
            "finalUrl": final_url,
            "status": status,
            "trustedDomain": original_domain,
            "verified": False,
            "attempts": attempts,
        }

        if final_domain != original_domain:
            record["verificationStatus"] = "untrusted_redirect"
            checked.append(record)
            errors.append(
                f"المصدر {index} ({url}) أعاد التوجيه إلى نطاق غير متوقع أو غير معتمد: {final_url}"
            )
            continue

        if not 200 <= status < 300:
            record["verificationStatus"] = f"http_{status}"
            checked.append(record)
            errors.append(
                f"تعذّر التحقق من المصدر {index} ({url}): HTTP {status} "
                f"بعد {len(attempts)} محاولة"
            )
            continue

        record["verified"] = True
        record["verificationStatus"] = "verified"
        checked.append(record)

    return errors, checked
def format_source_records(sources: object) -> str:
    """Render structured source citations safely for YouTube descriptions."""
    if not isinstance(sources, list):
        return ""
    rows: list[str] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        title = str(source.get("title") or "").strip()
        url = str(source.get("url") or "").strip()
        supports = str(source.get("supports") or "").strip()
        if not title or not url:
            continue
        row = f"{title} — {url}"
        if supports:
            row += f"\nيدعم: {supports}"
        rows.append(row)
    return "\n".join(rows)
