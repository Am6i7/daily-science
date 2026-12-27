"""Publish a validated long-form + Short preview as a private pair, then schedule both."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from media_qc import validate_long_file, validate_media_file
from publishing import publish_pair

LONG_PATH = Path("preview/final_long.mp4")
SHORT_PATH = Path("preview/final_short.mp4")
SHORT_MAX_SECONDS = 65.0
PUBLISH_UTC = (14, 53)


def clean(value):
    return str(value).replace("<", "").replace(">", "")


def cut_bytes(value, limit):
    return clean(value).encode("utf-8")[:limit].decode("utf-8", "ignore")


def trim_tags(tags):
    kept, size = [], 0
    for tag in map(clean, tags):
        size += len(tag) + 3
        if size > 480:
            break
        kept.append(tag)
    return kept


def target_status():
    privacy = os.environ.get("PRIVACY") or "public"
    if privacy not in {"public", "unlisted", "private"}:
        raise ValueError("PRIVACY must be public, unlisted, or private")
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if privacy == "public":
        now = datetime.now(timezone.utc)
        at = now.replace(hour=PUBLISH_UTC[0], minute=PUBLISH_UTC[1], second=0, microsecond=0)
        if at - now <= timedelta(minutes=30):
            at += timedelta(days=1)
        status.update(privacyStatus="private", publishAt=at.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return status


def upload(yt, path, title, description, tags):
    body = {
        "snippet": {
            "title": clean(title)[:100],
            "description": cut_bytes(description, 5000),
            "tags": trim_tags(tags),
            "categoryId": "27",
            "defaultLanguage": "ar",
            "defaultAudioLanguage": "ar",
        },
        # Both assets stay private until both uploads and both status updates succeed.
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }
    request = yt.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True),
    )
    response = None
    while response is None:
        _, response = request.next_chunk(num_retries=5)
    return response["id"]


def set_thumbnail(yt_edit, video_id, path):
    if not path.is_file():
        print("thumbnail unavailable:", path.name)
        return
    try:
        if path.stat().st_size >= 2_000_000:
            raise ValueError("thumbnail exceeds 2 MB")
        yt_edit.thumbnails().set(
            videoId=video_id, media_body=MediaFileUpload(str(path))
        ).execute()
        print("thumbnail uploaded:", video_id)
    except Exception as exc:
        print("thumbnail failed:", video_id, type(exc).__name__, str(exc)[:180])


data = json.loads(Path("preview/metadata.json").read_text(encoding="utf-8"))
history_path = Path("topics.json")
history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
if data["topic"] in history:
    raise SystemExit("This topic is already in topics.json; refusing a duplicate upload.")
if (os.environ.get("PRIVACY") or "public") not in {"public", "unlisted", "private"}:
    raise SystemExit("PRIVACY must be public, unlisted, or private; nothing was uploaded.")

# Validate the complete pair before either YouTube upload.
if not LONG_PATH.is_file() or not SHORT_PATH.is_file():
    raise SystemExit("Both preview/final_long.mp4 and preview/final_short.mp4 are required; nothing was uploaded.")
long_seconds = validate_long_file(LONG_PATH)
short_seconds = validate_media_file(SHORT_PATH, expected_width=1080, expected_height=1920)
if short_seconds > SHORT_MAX_SECONDS:
    raise SystemExit(f"Short is {short_seconds:.1f}s; the channel limit is {SHORT_MAX_SECONDS:.0f}s.")
print(f"preflight passed: long={long_seconds:.1f}s 1280x720; short={short_seconds:.1f}s 1080x1920")

# Require a dedicated edit-capable connection before uploading anything.
required = ("YTCLIENTID_EDIT", "YTCLIENTSECRET_EDIT", "YTREFRESH_EDIT")
missing = [name for name in required if not os.environ.get(name)]
if missing:
    raise SystemExit("Missing edit-capable YouTube credentials: " + ", ".join(missing) + "; nothing was uploaded.")

upload_credentials = Credentials(
    None, refresh_token=os.environ["YTREFRESH"], client_id=os.environ["YTCLIENTID"],
    client_secret=os.environ["YTCLIENTSECRET"], token_uri="https://oauth2.googleapis.com/token",
)
edit_credentials = Credentials(
    None, refresh_token=os.environ["YTREFRESH_EDIT"], client_id=os.environ["YTCLIENTID_EDIT"],
    client_secret=os.environ["YTCLIENTSECRET_EDIT"], token_uri="https://oauth2.googleapis.com/token",
)
yt = build("youtube", "v3", credentials=upload_credentials)
yt_edit = build("youtube", "v3", credentials=edit_credentials)

long_id = upload(
    yt, LONG_PATH, data["title"], data["final_description"], data.get("tags", [])[:15]
)
print("long video uploaded privately:", long_id)

short = data.get("short") or {}
short_title = (short.get("title") or data["title"]).replace("#Shorts", "").strip()[:88] + " #Shorts"
short_description = (
    (short.get("description") or data["description"])
    + "\n\nالفيديو الكامل: https://youtu.be/" + long_id
    + "\n\n#Shorts\n\nمقاطع الفيديو: Pixabay"
)
short_id = upload(
    yt, SHORT_PATH, short_title, short_description,
    data.get("tags", [])[:10] + ["Shorts"],
)
print("Short uploaded privately:", short_id)


def update_status(video_id, status):
    return yt_edit.videos().update(
        part="status", body={"id": video_id, "status": status}
    ).execute()


# If either scheduling update fails, publish_pair attempts to return BOTH to private.
publish_pair(update_status, long_id, short_id, target_status())
print("both videos scheduled/released successfully")

history.append(data["topic"])
history_path.write_text(json.dumps(history, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

set_thumbnail(yt_edit, long_id, Path("preview/thumb.jpg"))
set_thumbnail(yt_edit, short_id, Path("preview/thumb_short.jpg"))
