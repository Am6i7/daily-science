"""Read back the five target YouTube titles without modifying any video."""
import json
import os

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def main():
    with open("title_updates.json", encoding="utf-8") as file:
        targets = json.load(file)
    credentials = Credentials(
        None,
        refresh_token=os.environ["YTREFRESH_EDIT"],
        client_id=os.environ["YTCLIENTID_EDIT"],
        client_secret=os.environ["YTCLIENTSECRET_EDIT"],
        token_uri="https://oauth2.googleapis.com/token",
    )
    api = build("youtube", "v3", credentials=credentials)
    ids = list(targets)
    response = api.videos().list(
        part="snippet,localizations",
        id=",".join(ids),
        maxResults=50,
    ).execute()
    found = {item["id"]: item for item in response.get("items", [])}
    print(f"returned={len(found)} requested={len(ids)}")
    for video_id, expected in targets.items():
        item = found.get(video_id)
        if not item:
            print(f"VIDEO {video_id}: NOT RETURNED")
            continue
        snippet = item.get("snippet") or {}
        loc = item.get("localizations") or {}
        print(f"VIDEO {video_id}")
        print("  snippet.title =", repr(snippet.get("title")))
        for code in ("ar", "en", "es", "fr"):
            print(f"  {code}.title =", repr((loc.get(code) or {}).get("title")))
        print("  expected.ar  =", repr(expected["ar"]["title"]))


if __name__ == "__main__":
    main()
