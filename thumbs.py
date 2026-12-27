"""render: يصنع الصور المصغرة المصححة في مجلد thumbs. upload: يرفعها إلى يوتيوب."""
import ast, io, json, os, pathlib, random, re, subprocess, sys, time

items = json.load(open("thumbs.json", encoding="utf-8"))
out = pathlib.Path("thumbs")

if sys.argv[1] == "render":
    import requests
    g = {"re": re, "requests": requests, "json": json, "random": random, "os": os, "subprocess": subprocess,
         "ai_art": None, "time": time}
    src = open("main.py", encoding="utf-8").read()
    for n in ast.parse(src).body:  # نستعير دالتي الصورة من main.py دون تشغيله
        if getattr(n, "name", "") in ("make_thumb", "pixabay_photo", "best_photo", "nasa_photos", "ai_art") or any(
                getattr(t, "id", "") == "SPACE" for t in getattr(n, "targets", [])):
            exec(ast.get_source_segment(src, n), g)
    out.mkdir(exist_ok=True)
    shorts = {"KHopiRCFl3c", "cvI6Qc1MhNs", "ImwigIbUyWI", "RrxDjUuftPg", "oCO0ffSrNzc", "tw45PTf62q4", "pBIoldC4A5s", "WtZ3qSAS6Tc"}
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
        background_url = entry[4] if len(entry) > 4 else None
        background_center = tuple(entry[5]) if len(entry) > 5 and isinstance(entry[5], list) and len(entry[5]) == 2 else (0.5, 0.5)
        mode = entry[7] if len(entry) > 7 else None
        if only and vid not in only:
            continue
        try:  # فشل صورة واحدة لا يضيّع الباقي
            g["make_thumb"](text, out=str(out / f"{vid}.jpg"), art_prompt=art_prompt, photo_query=query,
                            vertical=vid in shorts, subject=subject,
                            background_url=background_url, background_center=background_center, background_mode=mode)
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
    # Upload exactly one image per call; the workflow invokes this sequentially.
    left, failed, limited = list(ids), 0, False
    for vid in ids[:1]:
        try:
            image_path = pathlib.Path(f"thumbs_approved/{vid}.jpg")
            if not image_path.is_file():
                raise FileNotFoundError(f"missing approved image: {image_path}")
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(image_path))).execute()
        except HttpError as e:
            print("failed", vid, str(e)[:300])
            if e.resp.status == 429:
                limited = True
                break
            failed += 1
            continue
        except Exception as e:
            print("failed", vid, type(e).__name__, str(e)[:200])
            failed += 1
            continue
        left.remove(vid)
        print("uploaded", vid)
        # Preserve source attribution for Creative Commons / NASA imagery.
        try:
            credit = items.get(vid, [None] * 7)[6]
            if credit:
                current = yt.videos().list(part="snippet", id=vid).execute().get("items", [])
                if current:
                    snippet = current[0]["snippet"]
                    description = snippet.get("description", "")
                    marker = "مصدر الصورة المصغّرة:"
                    if marker not in description:
                        snippet["description"] = (description.rstrip() + "\n\n" + credit)[:4900]
                        body_snippet = {
                            "title": snippet["title"],
                            "description": snippet["description"],
                            "categoryId": snippet["categoryId"],
                            "tags": snippet.get("tags", []),
                        }
                        if snippet.get("defaultLanguage"):
                            body_snippet["defaultLanguage"] = snippet["defaultLanguage"]
                        if snippet.get("defaultAudioLanguage"):
                            body_snippet["defaultAudioLanguage"] = snippet["defaultAudioLanguage"]
                        yt.videos().update(
                            part="snippet",
                            body={"id": vid, "snippet": body_snippet},
                        ).execute()
                        print("thumbnail source credit added", vid)
        except Exception as e:
            print("thumbnail source credit warning", vid, type(e).__name__, str(e)[:180])
    pending.write_text("".join(v + "\n" for v in left))
    print("still pending:", len(left))
    raise SystemExit(75 if limited else 1 if failed else 0)
