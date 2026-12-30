import json, os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

required = ["YTCLIENTID_EDIT", "YTCLIENTSECRET_EDIT", "YTREFRESH_EDIT"]
missing = [x for x in required if not os.getenv(x)]
if missing:
    raise SystemExit("Missing required GitHub Secrets: " + ", ".join(missing))

creds = Credentials(
    None,
    refresh_token=os.environ["YTREFRESH_EDIT"],
    client_id=os.environ["YTCLIENTID_EDIT"],
    client_secret=os.environ["YTCLIENTSECRET_EDIT"],
    token_uri="https://oauth2.googleapis.com/token",
)
yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

channels = yt.channels().list(part="contentDetails,statistics,snippet", mine=True, maxResults=5).execute().get("items", [])
if not channels:
    raise SystemExit("No YouTube channel returned for the edit account.")
channel = channels[0]
uploads_id = channel["contentDetails"]["relatedPlaylists"]["uploads"]

ids, token = [], None
while True:
    page = yt.playlistItems().list(part="contentDetails", playlistId=uploads_id, maxResults=50, pageToken=token).execute()
    ids.extend(x["contentDetails"]["videoId"] for x in page.get("items", []) if x.get("contentDetails", {}).get("videoId"))
    token = page.get("nextPageToken")
    if not token:
        break

videos = []
for i in range(0, len(ids), 50):
    batch = yt.videos().list(part="snippet,contentDetails,status,statistics", id=",".join(ids[i:i+50]), maxResults=50).execute()
    videos.extend(batch.get("items", []))

public = []
for v in videos:
    if v.get("status", {}).get("privacyStatus") != "public":
        continue
    sn = v.get("snippet", {})
    cd = v.get("contentDetails", {})
    thumbs = sn.get("thumbnails", {})
    thumb = thumbs.get("maxres") or thumbs.get("standard") or thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}
    public.append({
        "id": v["id"],
        "title": sn.get("title", ""),
        "description": (sn.get("description") or "")[:1200],
        "publishedAt": sn.get("publishedAt"),
        "duration": cd.get("duration"),
        "views": int(v.get("statistics", {}).get("viewCount", 0)),
        "likes": int(v.get("statistics", {}).get("likeCount", 0)),
        "comments": int(v.get("statistics", {}).get("commentCount", 0)),
        "tags": sn.get("tags", [])[:20],
        "thumbnailUrl": thumb.get("url"),
        "privacyStatus": "public",
    })

public.sort(key=lambda x: x.get("publishedAt") or "", reverse=True)
catalog = {
    "channel": channel.get("snippet", {}).get("title"),
    "channelId": channel.get("id"),
    "publicVideoCount": len(public),
    "videos": public,
}
print("PUBLIC_VIDEO_CATALOG_JSON=" + json.dumps(catalog, ensure_ascii=False))
for v in public:
    print("STAT", v["publishedAt"], v["duration"], v["views"], v["likes"], v["comments"], v["id"], v["title"], sep=" | ")
print("SUBSCRIBERS", channel.get("statistics", {}).get("subscriberCount"))
summary = os.getenv("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as f:
        f.write("# Public video catalog\\n\\n")
        f.write(f"Channel: **{catalog['channel']}** — {len(public)} public videos\\n\\n")
        f.write("| Video | Duration | Published | ID |\\n|---|---:|---|---|\\n")
        for v in public:
            f.write(f"| {v['title'].replace('|','/')} | {v.get('duration') or '—'} | {v.get('publishedAt') or '—'} | `{v['id']}` |\\n")
