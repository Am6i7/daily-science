"""render: يصنع الصور المصغرة المصححة في مجلد thumbs. upload: يرفعها إلى يوتيوب."""
import ast, io, json, os, pathlib, random, subprocess, sys

items = json.load(open("thumbs.json", encoding="utf-8"))
out = pathlib.Path("thumbs")

if sys.argv[1] == "render":
    import requests
    g = {"requests": requests, "json": json, "random": random, "os": os, "subprocess": subprocess, "ai_art": None}
    src = open("main.py", encoding="utf-8").read()
    for n in ast.parse(src).body:  # نستعير دالتي الصورة من main.py دون تشغيله
        if getattr(n, "name", "") in ("make_thumb", "pixabay_photo", "best_photo"):
            exec(ast.get_source_segment(src, n), g)
    out.mkdir(exist_ok=True)
    # اختيار أنسب صورة بمساعدة Gemini، كما في main.py
    from google import genai
    g["client"], g["m"] = genai.Client(api_key=os.environ["GEMINIAPIKEY"]), "gemini-3.8-flash"
    for vid, (text, query) in items.items():
        g["make_thumb"](text, out=str(out / f"{vid}.jpg"), accent="#00E5FF", photo_query=query, vertical=True)
        print("rendered", vid)
else:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    yt = build("youtube", "v3", credentials=Credentials(
        None, refresh_token=os.environ["YTREFRESH"], client_id=os.environ["YTCLIENTID"],
        client_secret=os.environ["YTCLIENTSECRET"], token_uri="https://oauth2.googleapis.com/token"))
    failed = 0
    for vid in items:
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(out / f"{vid}.jpg"))).execute()
            print("uploaded", vid)
        except Exception as e:
            failed += 1
            print("failed", vid, str(e)[:300])
    raise SystemExit(1 if failed else 0)
