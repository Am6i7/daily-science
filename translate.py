"""يضيف عنوانًا ووصفًا بالإنجليزية والإسبانية والبرتغالية للفيديوهات القديمة دون تغيير العربي."""
import json, os, re
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                    client_id=os.environ["YTCLIENTID"],
                    client_secret=os.environ["YTCLIENTSECRET"],
                    token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds)

done = skipped = failed = 0
for vid, langs in json.load(open("translations.json", encoding="utf-8")).items():
    try:
        items = yt.videos().list(part="snippet,localizations", id=vid).execute()["items"]
        sn, loc = items[0]["snippet"], items[0].get("localizations", {})
        missing = [c for c in langs if c not in loc]  # لا نكتب فوق ترجمة موجودة
        if not missing:
            skipped += 1
            continue
        # نبقي المصادر والروابط كما هي
        keep = [x for x in sn["description"].splitlines() if re.search(r"https?://|\w\.(gov|org|com|int)\b", x)]
        for code in missing:
            title, desc = langs[code]
            loc[code] = {"title": title, "description": "\n".join([desc, ""] + keep).strip()}
        loc["ar"] = {"title": sn["title"], "description": sn["description"]}
        snippet = {k: sn[k] for k in ("title", "description", "categoryId", "tags", "defaultAudioLanguage") if k in sn}
        snippet["defaultLanguage"] = "ar"
        yt.videos().update(part="snippet,localizations",
                           body={"id": vid, "snippet": snippet, "localizations": loc}).execute()
        done += 1
        print("translated", vid)
    except HttpError as e:
        failed += 1
        print("failed", vid, str(e)[:300])
        if "insufficient" in str(e).lower():
            print("رمز YouTube لا يملك صلاحية التعديل؛ لم يتغير شيء.")
            break
    except Exception as e:
        failed += 1
        print("failed", vid, type(e).__name__, str(e)[:200])
print(f"done={done} skipped={skipped} failed={failed}")
raise SystemExit(1 if failed else 0)
