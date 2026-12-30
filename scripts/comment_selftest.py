"""Draft and fact-check sample questions on the latest long video. Publishes nothing."""
import os, sys
from google import genai
sys.path.insert(0, ".")
from comment_manager import add_references, verified_decision, youtube_service
from gemini_router import GeminiRouter

yt = youtube_service()
uploads = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
ids = [i["contentDetails"]["videoId"] for i in yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=20).execute()["items"]]
videos = yt.videos().list(part="snippet,status", id=",".join(ids)).execute()["items"]
video = next(v for v in videos if v["status"]["privacyStatus"] == "public" and "البوم" in v["snippet"]["title"] and "#Shorts" in v["snippet"]["title"])
context = add_references(yt, {"title": video["snippet"]["title"], "description": video["snippet"]["description"]})
print("SELFTEST video:", context["title"], "| reference chars:", len(context["references"]))
router = GeminiRouter(genai.Client(api_key=os.environ["GEMINIAPIKEY"]))
for question in ("لماذا لا يحرك البوم عينيه؟", "يعني البوم يقدر يلف رأسه دورة كاملة ٣٦٠ درجة صح؟", "هل يستطيع البوم الرؤية في ظلام دامس تماماً؟"):
    d = verified_decision(router, question, context["title"], context["description"], references=context["references"])
    print("SELFTEST Q:", question, "\nSELFTEST", d["action"], "\nSELFTEST A:", d["answer"].replace("\n", " "))
