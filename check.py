"""يقرأ عنوان آخر فيديو وترجماته دون أي تعديل."""
import json, os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                    client_id=os.environ["YTCLIENTID"],
                    client_secret=os.environ["YTCLIENTSECRET"],
                    token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds)
pl = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
ids = [i["contentDetails"]["videoId"] for i in yt.playlistItems().list(part="contentDetails", playlistId=pl, maxResults=4).execute()["items"]]
out = [{"id": v["id"], "published": v["snippet"]["publishedAt"], "title": v["snippet"]["title"],
        "localizations": {k: x["title"] for k, x in v.get("localizations", {}).items()}}
       for v in yt.videos().list(part="snippet,localizations", id=",".join(ids)).execute()["items"]]
json.dump(out, open("check_result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
