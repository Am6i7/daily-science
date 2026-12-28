"""Update Arabic and translated titles for the five approved Daily Science Shorts."""
import json
import os
import time

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


def youtube_client():
    credentials = Credentials(
        None,
        refresh_token=os.environ["YTREFRESH_EDIT"],
        client_id=os.environ["YTCLIENTID_EDIT"],
        client_secret=os.environ["YTCLIENTSECRET_EDIT"],
        token_uri="https://oauth2.googleapis.com/token",
    )
    return build("youtube", "v3", credentials=credentials)


def fetch_videos(api, video_ids):
    found = {}
    for offset in range(0, len(video_ids), 50):
        response = api.videos().list(
            part="snippet,localizations",
            id=",".join(video_ids[offset:offset + 50]),
            maxResults=50,
        ).execute()
        found.update({item["id"]: item for item in response.get("items", [])})
    return found


def update_one(api, video_id, item, localized):
    snippet = item.get("snippet") or {}
    localizations = dict(item.get("localizations") or {})
    arabic = localized["ar"]

    # Preserve each existing translated description; only add a new translated
    # description when the target language does not yet have one.
    for language in ("en", "es", "pt", "fr"):
        update = localized[language]
        current = dict(localizations.get(language) or {})
        description = current.get("description") or update.get("description") or snippet.get("description", "")
        localizations[language] = {
            "title": update["title"],
            "description": description,
        }

    localizations["ar"] = {
        "title": arabic["title"],
        "description": snippet.get("description", ""),
    }

    update_snippet = {
        key: snippet[key]
        for key in (
            "description",
            "categoryId",
            "tags",
            "defaultAudioLanguage",
        )
        if key in snippet
    }
    update_snippet["title"] = arabic["title"]
    update_snippet["defaultLanguage"] = "ar"

    attempts = 0
    while True:
        try:
            api.videos().update(
                part="snippet,localizations",
                body={
                    "id": video_id,
                    "snippet": update_snippet,
                    "localizations": localizations,
                },
            ).execute()
            break
        except HttpError as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            if status in (429, 500, 502, 503, 504) and attempts < 3:
                delay = 2 ** (attempts + 1)
                print(f"retry title update {video_id} after {delay}s (HTTP {status})")
                time.sleep(delay)
                attempts += 1
                continue
            raise

    # YouTube's read endpoint may briefly return a cached resource immediately
    # after a successful videos.update. Poll for eventual consistency.
    expected = {
        "ar": arabic["title"],
        "en": localized["en"]["title"],
        "es": localized["es"]["title"],
        "pt": localized["pt"]["title"],
        "fr": localized["fr"]["title"],
    }
    last_values = {}
    for attempt in range(6):
        confirmed = api.videos().list(
            part="snippet,localizations", id=video_id, maxResults=1
        ).execute().get("items", [])
        if confirmed:
            saved = confirmed[0]
            saved_localizations = saved.get("localizations") or {}
            last_values = {
                "snippet": (saved.get("snippet") or {}).get("title"),
                **{
                    code: (saved_localizations.get(code) or {}).get("title")
                    for code in ("ar", "en", "es", "pt", "fr")
                },
            }
            if (
                last_values["snippet"] == expected["ar"]
                and all(last_values[code] == expected[code] for code in ("ar", "en", "es", "pt", "fr"))
            ):
                return
        if attempt < 5:
            delay = min(8, 2 ** attempt)
            print(f"waiting {delay}s for YouTube metadata to become readable: {video_id}")
            time.sleep(delay)

    raise RuntimeError(
        f"title verification failed after retries for {video_id}; "
        f"saved={last_values!r}; expected={expected!r}"
    )


def main():
    with open("title_updates.json", encoding="utf-8") as file:
        updates = json.load(file)
    api = youtube_client()
    items = fetch_videos(api, list(updates))
    done = skipped = failed = 0

    for video_id, localized in updates.items():
        item = items.get(video_id)
        if item is None:
            skipped += 1
            print("skip video not returned by this channel/API:", video_id)
            continue
        try:
            update_one(api, video_id, item, localized)
            done += 1
            print("updated and verified:", video_id)
        except Exception as exc:
            failed += 1
            print("failed:", video_id, type(exc).__name__, str(exc)[:250])

    print(f"updated={done} skipped={skipped} failed={failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
