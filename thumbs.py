"""render: يصنع الصور المصغرة المصححة في مجلد thumbs. upload: يرفعها إلى يوتيوب."""
import ast, io, json, os, pathlib, random, re, subprocess, sys, time

items = json.load(open("thumbs.json", encoding="utf-8"))
out = pathlib.Path("thumbs")

if sys.argv[1] == "render":
    import requests
    g = {"re": re, "requests": requests, "json": json, "random": random, "os": os, "subprocess": subprocess, "ai_art": None}
    src = open("main.py", encoding="utf-8").read()
    for n in ast.parse(src).body:  # نستعير دالتي الصورة من main.py دون تشغيله
        if getattr(n, "name", "") in ("make_thumb", "pixabay_photo", "best_photo", "nasa_photos", "ai_art") or any(
                getattr(t, "id", "") == "SPACE" for t in getattr(n, "targets", [])):
            exec(ast.get_source_segment(src, n), g)
    out.mkdir(exist_ok=True)
    shorts = {"cvI6Qc1MhNs", "ImwigIbUyWI", "RrxDjUuftPg", "oCO0ffSrNzc", "tw45PTf62q4", "pBIoldC4A5s", "WtZ3qSAS6Tc"}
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
    for vid, entry in items.items():
        text, query, subject = entry[:3]
        art_prompt = entry[3] if len(entry) > 3 else None
        source_url = entry[4] if len(entry) > 4 else None
        source_credit = entry[5] if len(entry) > 5 else None
        source_treatment = entry[6] if len(entry) > 6 else None
        source_crop = entry[7] if len(entry) > 7 else None
        if only and vid not in only:
            continue
        try:  # فشل صورة واحدة لا يضيّع الباقي
            g["make_thumb"](text, out=str(out / f"{vid}.jpg"), art_prompt=art_prompt, photo_query=query,
                            vertical=vid in shorts, subject=subject, source_url=source_url,
                            source_credit=source_credit, source_treatment=source_treatment,
                            source_crop=source_crop)
            if vid in ("QXEmo2mX3Tg", "hU3ccKgjGuk"):  # نسخة بلا كتابة للمقارنة
                g["make_thumb"]("", out=str(out / f"{vid}_notext.jpg"), photo_query=query, subject=subject)
            print(time.strftime("%H:%M:%S"), "rendered", vid)
            publish()
        except Exception as e:
            missing += 1
            print("failed", vid, str(e)[:150])
        time.sleep(20)  # Pixabay يحدّ عدد الطلبات في الدقيقة
    print("missing:", missing)
else:  # يرفع الصور المعتمدة المنتظرة، ويكمل في اليوم التالي إن منعه حد يوتيوب
    pending = pathlib.Path("thumbs_pending.txt")
    ids = pending.read_text().split() if pending.exists() else []
    if not ids:
        print("nothing pending")
        raise SystemExit(0)
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    yt = build("youtube", "v3", credentials=Credentials(
        None, refresh_token=os.environ["YTREFRESH"], client_id=os.environ["YTCLIENTID"],
        client_secret=os.environ["YTCLIENTSECRET"], token_uri="https://oauth2.googleapis.com/token"))
    limit_file = pathlib.Path(".thumbnail-upload-limit")
    try:
        limit = int(limit_file.read_text(encoding="utf-8").strip()) if limit_file.exists() else 3
    except ValueError:
        raise SystemExit("invalid .thumbnail-upload-limit; expected an integer")
    limit = max(1, min(limit, 3))
    left, failed = list(ids), 0
    for vid in ids[:limit]:  # نترك متسعًا لصور الفيديو اليومي
        try:
            yt.thumbnails().set(videoId=vid,
                                media_body=MediaFileUpload(f"thumbs_approved/{vid}.jpg")).execute()
        except HttpError as e:
            print("failed", vid, str(e)[:300])
            if e.resp.status == 429:  # بلغنا الحد: الباقي غدًا
                break
            failed += 1
            continue
        left.remove(vid)
        print("uploaded", vid)
    pending.write_text("".join(v + "\n" for v in left))
    limit_file.unlink(missing_ok=True)  # حدّ مؤقت لمهمة واحدة فقط
    print("still pending:", len(left))
    raise SystemExit(1 if failed else 0)
