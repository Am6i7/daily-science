"""ينشر فيديو التجربة نفسه (ملفات preview) دون صنعه من جديد."""
import os, json, pathlib
from datetime import timedelta
from production_schedule import youtube_status, publication_time
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

d = json.load(open("preview/metadata.json", encoding="utf-8"))
hist = json.load(open("topics.json", encoding="utf-8")) if os.path.exists("topics.json") else []
if d["topic"] in hist:
    raise SystemExit("هذا الموضوع منشور من قبل، لن أرفعه مرتين")


def clean(s):
    return str(s).replace("<", "").replace(">", "")


def upload(yt, path, title, description, tags, status=None):
    kept, size = [], 0
    for t in map(clean, tags):
        size += len(t) + 3
        if size <= 480:
            kept.append(t)
    body = {
        "snippet": {"title": clean(title)[:100],
                    "description": clean(description).encode()[:5000].decode("utf-8", "ignore"),
                    "tags": kept, "categoryId": "27",
                    "defaultLanguage": "ar", "defaultAudioLanguage": "ar"},
        "status": status or youtube_status(privacy=os.environ.get("PRIVACY") or "public"),
    }
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk(num_retries=5)
    return resp["id"]


creds = Credentials(None, refresh_token=os.environ["YTREFRESH"], client_id=os.environ["YTCLIENTID"],
                    client_secret=os.environ["YTCLIENTSECRET"], token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds)

long_status = youtube_status(privacy=os.environ.get("PRIVACY") or "public")
vid = upload(yt, "preview/final_long.mp4", d["title"], d["final_description"], d.get("tags", [])[:15], status=long_status)
long_go_live = publication_time(long_status)
print("long video uploaded:", vid, "| planned go-live:", long_go_live.isoformat())
hist.append(d["topic"])
json.dump(hist, open("topics.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
try:
    yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload("preview/thumb.jpg")).execute()
    print("thumbnail OK")
except Exception as e:
    print("thumbnail failed:", e)

if os.path.exists("preview/final_short.mp4"):
    sd = d.get("short") or {}
    short_status = youtube_status(
        privacy=os.environ.get("PRIVACY") or "public",
        not_before=long_go_live + timedelta(hours=48),
    )
    short_id = upload(yt, "preview/final_short.mp4",
                      (sd.get("title") or d["title"])[:88] + " #Shorts",
                      (sd.get("description") or d["description"]) + "\n\nالفيديو الكامل: https://youtu.be/" + vid
                      + "\n\n#Shorts\n\nمقاطع الفيديو: Pixabay",
                      d.get("tags", [])[:10] + ["Shorts"], status=short_status)
    print("short uploaded:", short_id, "| planned go-live:", short_status.get("publishAt", "not scheduled by privacy setting"))
    short_cover = pathlib.Path("preview/thumb_short.jpg")
    if short_cover.is_file():
        try:
            yt.thumbnails().set(videoId=short_id, media_body=MediaFileUpload(str(short_cover))).execute()
            print("Short thumbnail OK")
        except Exception as e:
            print("Short thumbnail upload failed:", e)
