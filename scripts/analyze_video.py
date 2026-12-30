"""Ask Gemini to watch and listen to a public YouTube video, next to our latest long upload.

Request file .analyze-request holds one YouTube URL. The report goes to the run log and summary.
"""
import os, time
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

PROMPT = """استمع وشاهد هذا الفيديو كاملًا، وأجب بالعربية من الصوت والصورة لا من العنوان. لا تخمّن ما لا تسمعه أو تراه.
1. الصوت: جنس الراوي ونبرته، هل يبدو بشريًا أم آليًا ولماذا، سرعة الإلقاء، تغيّر النبرة، السكتات، أخطاء النطق (مع التوقيت).
2. الموسيقى والمؤثرات: نوعها ومستواها مقارنة بالصوت، ومتى تتغير.
3. المونتاج: متوسط مدة اللقطة، الانتقالات، النصوص على الشاشة، مطابقة اللقطات للكلام (أمثلة بالتوقيت).
4. أهم ثلاث نقاط قوة وثلاث نقاط ضعف."""


def latest_long():
    env = os.environ
    api = build("youtube", "v3", cache_discovery=False, credentials=Credentials(
        None, refresh_token=env["YTREFRESH_EDIT"], client_id=env["YTCLIENTID_EDIT"],
        client_secret=env["YTCLIENTSECRET_EDIT"], token_uri="https://oauth2.googleapis.com/token"))
    mine = api.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    ids = [i["contentDetails"]["videoId"] for i in api.playlistItems().list(
        part="contentDetails", playlistId=mine["contentDetails"]["relatedPlaylists"]["uploads"],
        maxResults=50).execute()["items"]]
    videos = api.videos().list(part="snippet,status", id=",".join(ids)).execute()["items"]
    longs = [v for v in videos if v["status"]["privacyStatus"] == "public"
             and "#Shorts" not in v["snippet"]["title"]]
    longs.sort(key=lambda v: v["snippet"]["publishedAt"], reverse=True)
    return "https://www.youtube.com/watch?v=" + longs[0]["id"]


def analyze(client, url):
    error = None
    for model in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
        for attempt in range(2):
            try:
                r = client.models.generate_content(
                    model=model,
                    contents=types.Content(parts=[
                        types.Part(file_data=types.FileData(file_uri=url)), types.Part(text=PROMPT)]),
                    config=types.GenerateContentConfig(media_resolution="MEDIA_RESOLUTION_LOW"))
                usage = r.usage_metadata
                return f"model: {model} | input tokens: {usage.prompt_token_count} " \
                       f"| {usage.prompt_tokens_details}\n\n{r.text}"
            except Exception as e:
                error = e
                print("failed", model, str(e)[:300])
                time.sleep(60)
    return f"ANALYSIS FAILED: {str(error)[:500]}"


client = genai.Client(api_key=os.environ["GEMINIAPIKEY"])
reference = open(".analyze-request", encoding="utf-8").read().strip()
for label, url in (("REFERENCE", reference), ("OURS", latest_long())):
    report = f"\n===== {label} {url} =====\n{analyze(client, url)}\n"
    print(report, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report)
