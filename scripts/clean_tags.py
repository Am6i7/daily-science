"""Remove unrelated hashtags and tags from public videos. Titles keep #Shorts only.

.cleantags-request holds "preview" or "apply". Old values are printed so a change can be undone.
"""
import os, re
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

JUNK = {"اقتباسات", "اكسبلور", "explore", "fyp", "foryou", "viral", "ترند", "trending", "لايك", "مشاهير"}
HASHTAG = re.compile(r"\s*#(?![Ss]horts\b)[\w_]+")


def clean_title(title):
    return re.sub(r"\s{2,}", " ", HASHTAG.sub("", title)).strip()


def is_junk(tag):
    return tag.strip().lstrip("#").lower() in JUNK


def clean_text(text):
    return re.sub(r"[ \t]*#(?:%s)(?![\w_])" % "|".join(JUNK), "", text, flags=re.I)


def main():
    apply = open(".cleantags-request", encoding="utf-8").read().split()[0] == "apply"
    api = build("youtube", "v3", cache_discovery=False, credentials=Credentials(
        None, refresh_token=os.environ["YTREFRESH_EDIT"], client_id=os.environ["YTCLIENTID_EDIT"],
        client_secret=os.environ["YTCLIENTSECRET_EDIT"], token_uri="https://oauth2.googleapis.com/token"))
    uploads = api.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    ids, token = [], None
    while True:
        page = api.playlistItems().list(part="contentDetails", maxResults=50, pageToken=token,
                                        playlistId=uploads["contentDetails"]["relatedPlaylists"]["uploads"]).execute()
        ids += [i["contentDetails"]["videoId"] for i in page["items"]]
        token = page.get("nextPageToken")
        if not token:
            break
    changed = failed = 0
    for i in range(0, len(ids), 50):
        for v in api.videos().list(part="snippet,localizations,status,contentDetails", id=",".join(ids[i:i + 50])).execute()["items"]:
            if v["status"]["privacyStatus"] != "public":
                continue
            sn, loc = v["snippet"], v.get("localizations") or {}
            tags = sn.get("tags", [])
            body = {k: sn[k] for k in ("title", "description", "categoryId", "tags", "defaultLanguage",
                                       "defaultAudioLanguage") if k in sn}
            body["title"] = clean_title(sn["title"]) or sn["title"]
            body["description"] = clean_text(sn.get("description", ""))
            body["tags"] = [t for t in tags if not is_junk(t)]
            short = re.fullmatch(r"PT(?:\d+S|1M)", v["contentDetails"]["duration"]) is not None
            if short and "#shorts" not in body["title"].lower() and len(body["title"]) <= 92:
                body["title"] += " #Shorts"
            new_loc = {code: {"title": clean_title(x["title"]) or x["title"],
                              "description": clean_text(x.get("description", ""))} for code, x in loc.items()}
            old_loc = {code: {"title": x["title"], "description": x.get("description", "")} for code, x in loc.items()}
            if (body["title"], body["description"], body["tags"], new_loc) == (
                    sn["title"], sn.get("description", ""), tags, old_loc):
                continue
            changed += 1
            print("CHANGE", v["id"], "| OLD:", sn["title"], "| NEW:", body["title"],
                  "| removed tags:", [t for t in tags if is_junk(t)])
            if not apply:
                continue
            request = {"id": v["id"], "snippet": body}
            if new_loc:
                body.setdefault("defaultLanguage", "ar")
                request["localizations"] = new_loc
            try:
                api.videos().update(part=",".join(k for k in request if k != "id"), body=request).execute()
                print("UPDATED", v["id"])
            except Exception as e:
                failed += 1
                print("FAILED", v["id"], str(e)[:200])
    print(f"RESULT changed={changed} failed={failed} apply={apply}")


if __name__ == "__main__":
    main()
