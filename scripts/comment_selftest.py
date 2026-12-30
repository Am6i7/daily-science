"""Draft and fact-check sample questions on the latest long video. Publishes nothing."""
import os, sys
from google import genai
sys.path.insert(0, ".")
from comment_manager import add_references, check_answer, generate_decision, youtube_service
from gemini_router import GeminiRouter

yt = youtube_service()
uploads = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
ids = [i["contentDetails"]["videoId"] for i in yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=20).execute()["items"]]
videos = yt.videos().list(part="snippet,status", id=",".join(ids)).execute()["items"]
video = next(v for v in videos if v["status"]["privacyStatus"] == "public" and "البوم" in v["snippet"]["title"] and "#Shorts" in v["snippet"]["title"])
context = add_references(yt, {"title": video["snippet"]["title"], "description": video["snippet"]["description"]})
print("SELFTEST video:", context["title"], "| reference chars:", len(context["references"]))
router = GeminiRouter(genai.Client(api_key=os.environ["GEMINIAPIKEY"]))
for question in ("لماذا لا يحرك البوم عينيه؟", "يعني البوم يقدر يلف رأسه دورة كاملة ٣٦٠ درجة صح؟"):
    d = generate_decision(router, question, context["title"], context["description"], references=context["references"])
    ok = d["action"] == "reply" and check_answer(router, question, d["answer"], context["title"], context["description"], context["references"])
    print("SELFTEST Q:", question, "\nSELFTEST", d["action"], "approved:", ok, "\nSELFTEST A:", d["answer"].replace("\n", " "))

from comment_manager import page_text, source_urls
for v in [x for x in videos if x["status"]["privacyStatus"] == "public"][:8]:
    text = v["snippet"]["description"]
    ctx = add_references(yt, {"description": text})
    print("SELFTEST DESC", v["id"], "| parent link:", "youtu.be/" in text, "| urls:",
          [(u, len(page_text(u))) for u in source_urls(ctx["description"])], "| refs:", len(ctx["references"]))
    if "البوم" in v["snippet"]["title"]:
        print("SELFTEST RAW", repr(text[:900]))
