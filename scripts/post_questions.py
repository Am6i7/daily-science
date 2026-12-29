"""نشر تعليق سؤال على فيديوهات Short القديمة (مرة واحدة لكل فيديو)."""
import os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

QUESTIONS = {
    "_XzRRfap3Xs": "برأيك: أي ميزة في البوم أذكى؟ 👇",
    "KHopiRCFl3c": "قبل هذا الفيديو، هل كنت تظن أن الدم في العروق أزرق؟ 👇",
    "pBIoldC4A5s": "هل سمعت من أهلك أن للقمر أثرًا على الزراعة؟ ماذا قالوا؟ 👇",
    "WtZ3qSAS6Tc": "كم مرة أضاعك الـGPS؟ وإلى أين أخذك؟ 👇",
    "cvI6Qc1MhNs": "أيهما أغرب في الأخطبوط: قلوبه الثلاثة أم أذرعه؟ 👇",
    "ImwigIbUyWI": "لو صارت البحار عذبة، ما أول شيء تتوقع أن يتغير؟ 👇",
    "RrxDjUuftPg": "ما اللون الذي كنت ترسم به الشمس وأنت صغير؟ 👇",
    "oCO0ffSrNzc": "هل رأيت يومًا برقًا بشكل غريب؟ صفه لنا 👇",
    "tw45PTf62q4": "ما أكثر شيء في الفضاء تتمنى أن تعرف سره؟ 👇",
}

creds = Credentials(None, refresh_token=os.environ["YTREFRESH_EDIT"], client_id=os.environ["YTCLIENTID_EDIT"],
                    client_secret=os.environ["YTCLIENTSECRET_EDIT"], token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
me = yt.channels().list(part="id", mine=True).execute()["items"][0]["id"]
failed = 0
for video_id, text in QUESTIONS.items():
    try:
        mine, token = False, None
        while not mine:
            page = yt.commentThreads().list(part="snippet", videoId=video_id, maxResults=100, pageToken=token).execute()
            mine = any(t["snippet"]["topLevelComment"]["snippet"].get("authorChannelId", {}).get("value") == me
                       for t in page.get("items", []))
            token = page.get("nextPageToken")
            if not token:
                break
        if mine:
            print("RESULT", video_id, "skipped: channel already commented")
            continue
        yt.commentThreads().insert(part="snippet", body={"snippet": {
            "videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}).execute()
        print("RESULT", video_id, "posted")
    except HttpError as exc:
        failed += 1
        print("RESULT", video_id, "failed:", exc.resp.status, str(exc)[:250])
raise SystemExit(1 if failed else 0)
