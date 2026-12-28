"""Add missing English, Spanish and French YouTube localizations without overwriting existing ones."""
import json
import os
import re
import time

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


creds = Credentials(
    None,
    refresh_token=os.environ["YTREFRESH"],
    client_id=os.environ["YTCLIENTID"],
    client_secret=os.environ["YTCLIENTSECRET"],
    token_uri="https://oauth2.googleapis.com/token",
)
yt = build("youtube", "v3", credentials=creds)

translation_data = json.load(open("translations.json", encoding="utf-8"))
video_ids = list(translation_data)
done = skipped = failed = 0


def clean_text(value, max_bytes):
    text = str(value or "").replace("<", "").replace(">", "").strip()
    return text.encode("utf-8")[:max_bytes].decode("utf-8", "ignore")


def fetch_video_metadata(ids):
    """Fetch up to 50 IDs per request and tolerate deleted/unavailable videos."""
    found = {}
    for offset in range(0, len(ids), 50):
        batch = ids[offset:offset + 50]
        try:
            response = yt.videos().list(
                part="snippet,localizations",
                id=",".join(batch),
                maxResults=50,
            ).execute()
            for item in response.get("items", []):
                found[item["id"]] = item
        except HttpError as exc:
            print("metadata batch failed:", str(exc)[:250])
            raise
    return found


videos = fetch_video_metadata(video_ids)

for vid, langs in translation_data.items():
    item = videos.get(vid)
    if not item:
        skipped += 1
        print("skip missing or unavailable video:", vid)
        continue
    if not isinstance(langs, dict):
        failed += 1
        print("skip malformed translation record:", vid)
        continue

    try:
        snippet = item.get("snippet") or {}
        current_localizations = item.get("localizations") or {}
        missing = [code for code in langs if code not in current_localizations]
        if not missing:
            skipped += 1
            continue

        # Preserve source references and existing links, while keeping each
        # localization inside YouTube's documented title/description limits.
        description = snippet.get("description", "")
        keep = [
            line for line in description.splitlines()
            if re.search(r"https?://|\b[\w.-]+\.(?:gov|org|com|int)\b", line, re.I)
        ]

        for code in missing:
            pair = langs.get(code)
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError(f"invalid {code} localization; expected [title, description]")
            title, desc = pair
            title = clean_text(title, 100)
            desc = clean_text(desc, 5000)
            if not title or not desc:
                raise ValueError(f"empty title or description for {code}")
            full_desc = "\n\n".join(part for part in [desc, "\n".join(keep)] if part)
            current_localizations[code] = {
                "title": title,
                "description": clean_text(full_desc, 5000),
            }

        # Keep the Arabic source localization and every pre-existing language.
        current_localizations["ar"] = {
            "title": snippet.get("title", ""),
            "description": description,
        }
        update_snippet = {
            key: snippet[key]
            for key in ("title", "description", "categoryId", "tags", "defaultAudioLanguage")
            if key in snippet
        }
        update_snippet["defaultLanguage"] = "ar"

        attempts = 0
        while True:
            try:
                yt.videos().update(
                    part="snippet,localizations",
                    body={
                        "id": vid,
                        "snippet": update_snippet,
                        "localizations": current_localizations,
                    },
                ).execute()
                break
            except HttpError as exc:
                status = getattr(getattr(exc, "resp", None), "status", None)
                if status in (429, 500, 502, 503, 504) and attempts < 3:
                    delay = min(30, 2 ** (attempts + 1))
                    print(f"retry localization update {vid} after {delay}s (HTTP {status})")
                    time.sleep(delay)
                    attempts += 1
                    continue
                raise

        done += 1
        print("translated", vid, "languages:", ", ".join(missing))
    except HttpError as exc:
        failed += 1
        print("failed", vid, str(exc)[:300])
        if "insufficient" in str(exc).lower() or "forbidden" in str(exc).lower():
            print("رمز YouTube لا يملك صلاحية التعديل؛ أوقف الترجمة دون تغيير الصلاحيات.")
            break
    except Exception as exc:
        failed += 1
        print("failed", vid, type(exc).__name__, str(exc)[:200])

print(f"done={done} skipped={skipped} failed={failed}")
raise SystemExit(1 if failed else 0)
