"""يصحح ترجمات عنوانين ويرفع صورة الفيديو الطويل، ثم يقرأ النتيجة."""
import json, os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                    client_id=os.environ["YTCLIENTID"],
                    client_secret=os.environ["YTCLIENTSECRET"],
                    token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds)

def family(title):
    return {c: title[c[:2]] for c in ("en", "en-US", "es", "es-US", "pt", "pt-BR")}

long_t = {"en": "Why Is Time Different in Space? The Secret of GPS Physics",
          "es": "¿Por qué el tiempo cambia en el espacio? El secreto del GPS",
          "pt": "Por que o tempo muda no espaço? O segredo da física do GPS"}
short_t = {"en": "GPS Clocks Run Ahead Daily! How Is Your Map Still Right? #Shorts",
           "es": "¡El GPS se adelanta cada día! ¿Cómo no falla tu mapa? #Shorts",
           "pt": "O GPS adianta todo dia! Como seu mapa não erra? #Shorts"}
plan = {"4on36ndGc8c": family(long_t),
        "WtZ3qSAS6Tc": {k: short_t[k] for k in ("en", "es", "pt")}}
plan["WtZ3qSAS6Tc"]["en-US"] = short_t["en"]

result = {}
for vid, titles in plan.items():
    item = yt.videos().list(part="snippet,localizations", id=vid).execute()["items"][0]
    sn, loc = item["snippet"], item.get("localizations", {})
    for code, t in titles.items():
        loc.setdefault(code, {"description": sn["description"]})["title"] = t
    snippet = {k: sn[k] for k in ("title", "description", "categoryId", "tags", "defaultLanguage", "defaultAudioLanguage") if k in sn}
    snippet.setdefault("defaultLanguage", "ar")
    yt.videos().update(part="snippet,localizations",
                       body={"id": vid, "snippet": snippet, "localizations": loc}).execute()
    after = yt.videos().list(part="snippet,localizations", id=vid).execute()["items"][0]
    result[vid] = {"title": after["snippet"]["title"],
                   "localizations": {k: x["title"] for k, x in after["localizations"].items()}}
try:
    yt.thumbnails().set(videoId="4on36ndGc8c", media_body=MediaFileUpload("thumb_4on36ndGc8c.png", mimetype="image/png")).execute()
    result["thumbnail"] = "ok"
except Exception as e:
    result["thumbnail"] = str(e)[:300]
json.dump(result, open("check_result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
