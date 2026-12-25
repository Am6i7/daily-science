"""render: يصنع الصور المصغرة المصححة في مجلد thumbs. upload: يرفعها إلى يوتيوب."""
import ast, io, json, os, pathlib, random, re, subprocess, sys, time

items = json.load(open("thumbs.json", encoding="utf-8"))
out = pathlib.Path("thumbs")

if sys.argv[1] == "render":
    import requests
    g = {"re": re, "requests": requests, "json": json, "random": random, "os": os, "subprocess": subprocess, "ai_art": None}
    src = open("main.py", encoding="utf-8").read()
    for n in ast.parse(src).body:  # نستعير دالتي الصورة من main.py دون تشغيله
        if getattr(n, "name", "") in ("make_thumb", "pixabay_photo", "best_photo"):
            exec(ast.get_source_segment(src, n), g)
    out.mkdir(exist_ok=True)
    shorts = {"cvI6Qc1MhNs", "ImwigIbUyWI", "RrxDjUuftPg", "oCO0ffSrNzc", "tw45PTf62q4"}
    # نحفظ الصورة المختارة حتى تتشارك نسخ المقارنة الخلفية نفسها
    fetch, cache = g["pixabay_photo"], {}

    def cached(q, vertical=False, subject=None):
        if (q, vertical) not in cache:
            cache[(q, vertical)] = fetch(q, vertical=vertical, subject=subject)
        return cache[(q, vertical)]

    g["pixabay_photo"] = cached
    # Gemini يختار أنسب صورة، كما في main.py
    from google import genai
    g["client"], g["m"] = genai.Client(api_key=os.environ["GEMINIAPIKEY"]), "gemini-3.5-flash-lite"
    g["time"] = time
    def publish():  # نحفظ أولاً بأول في فرع المعاينة، فلا يضيع شيء إن توقفت المهمة
        for cmd in (["git", "add", "-f", "thumbs"], ["git", "commit", "-qm", "thumbnail preview"],
                    ["git", "push", "-qf", "origin", "HEAD:thumbs-preview"]):
            subprocess.run(cmd, check=False)

    missing = 0
    only = [w for w in pathlib.Path(".thumbs-request").read_text().split() if w in items]
    for vid, (text, query, subject) in items.items():
        if only and vid not in only:
            continue
        try:  # فشل صورة واحدة لا يضيّع الباقي
            g["make_thumb"](text, out=str(out / f"{vid}.jpg"), photo_query=query,
                            vertical=vid in shorts, subject=subject)
            if vid in ("QXEmo2mX3Tg", "hU3ccKgjGuk"):  # نسخة بلا كتابة للمقارنة
                g["make_thumb"]("", out=str(out / f"{vid}_notext.jpg"), photo_query=query, subject=subject)
            print(time.strftime("%H:%M:%S"), "rendered", vid)
            publish()
        except Exception as e:
            missing += 1
            print("failed", vid, str(e)[:150])
        time.sleep(20)  # Pixabay يحدّ عدد الطلبات في الدقيقة
    print("missing:", missing)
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
