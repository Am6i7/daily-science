import os, json, random, subprocess, asyncio, pathlib, requests, re, time
from google import genai
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

VOICE = "ar-SA-HamedNeural"
W = pathlib.Path("work")
W.mkdir(exist_ok=True)
LONG = W / "long"

LONG_STYLE = "FontName=Noto Naskh Arabic,FontSize=20,PrimaryColour=&HFFFFFF&,OutlineColour=&H000000&,Outline=2,Alignment=2,MarginV=40"
SHORT_STYLE = "FontName=Noto Naskh Arabic,FontSize=13,PrimaryColour=&HFFFFFF&,OutlineColour=&H000000&,Outline=2,Bold=1,Alignment=2,MarginV=75"

hist = json.load(open("topics.json", encoding="utf-8")) if os.path.exists("topics.json") else []
PROMPT = open("prompt.txt", encoding="utf-8").read().replace("HISTORY", " | ".join(hist[-80:]))


def sh(a):
    subprocess.run(a, check=True, capture_output=True)


def dur(p):
    o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True, check=True)
    return float(o.stdout.strip())


client = genai.Client(api_key=os.environ["GEMINIAPIKEY"])


def candidate_models():
    first = os.environ.get("GEMINIMODEL") or "gemini-3.5-flash-lite"
    names = [first]
    bad = ("image", "tts", "embedding", "live", "audio", "vision", "robotics", "computer", "imagen", "veo", "aqa", "thinking-exp")
    try:
        for mo in client.models.list():
            n = mo.name.replace("models/", "")
            acts = getattr(mo, "supported_actions", None) or []
            if "generateContent" in acts and n.startswith("gemini") and not any(b in n for b in bad):
                names.append(n)
    except Exception as e:
        print("list models failed:", e)
    seen, out = set(), []
    for n in sorted(names[1:], key=lambda x: (("flash" not in x), ("lite" not in x), x)):
        if n not in seen and n != first:
            seen.add(n)
            out.append(n)
    return [first] + out[:8]


d = None
cands = candidate_models()
print("models to try:", cands)
for rnd in range(4):
    for m in cands:
        try:
            r = client.models.generate_content(
                model=m,
                contents=PROMPT,
                config={"response_mime_type": "application/json"},
            )
            d = json.loads(r.text)
            print("OK with", m)
            break
        except Exception as e:
            print("round", rnd + 1, m, "failed:", str(e)[:150])
            time.sleep(10)
    if d is not None:
        break
    time.sleep(60 * (rnd + 1))
if d is None:
    raise RuntimeError("Gemini failed on all models")


def pixabay(q, out):
    for query in [q, "space", "nature"]:
        j = requests.get("https://pixabay.com/api/videos/",
                         params={"key": os.environ["PIXABAYKEY"], "q": query,
                                 "per_page": 30, "safesearch": "true"},
                         timeout=30).json()
        hits = [h for h in j.get("hits", []) if h.get("duration", 0) >= 5]
        if hits:
            v = random.choice(hits)["videos"]
            link = (v.get("medium") or v.get("small") or v.get("tiny"))["url"]
            open(out, "wb").write(requests.get(link, timeout=120).content)
            return
    raise RuntimeError("no clip found")


async def tts(t, p):
    await edge_tts.Communicate(t, VOICE, rate="-10%").save(str(p))


def ts(s):
    h = int(s // 3600)
    m = int(s % 3600 // 60)
    x = s % 60
    return f"{h:02d}:{m:02d}:{x:06.3f}".replace(".", ",")


def build_video(scenes, tag, w, h, style, per_chunk):
    D = W / tag
    D.mkdir(exist_ok=True)
    srt, t0, parts = [], 0.0, []
    for i, sc in enumerate(scenes):
        a, c, o = D / f"a{i}.mp3", D / f"c{i}.mp4", D / f"s{i}.mp4"
        aw = D / f"a{i}.wav"
        asyncio.run(tts(sc["narration"], a))
        pixabay(sc["visual_query_en"], c)
        sh(["ffmpeg", "-y", "-i", str(a), "-ar", "44100", "-ac", "1", str(aw)])
        L = dur(aw) + 0.7
        sh(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(c), "-i", str(aw), "-t", f"{L:.2f}",
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,format=yuv420p",
            "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
            "-c:a", "aac", "-ar", "44100", str(o)])
        words = re.sub(r"[\u064B-\u0652\u0670]", "", sc["narration"]).split()
        n = max(1, len(words) // per_chunk + (1 if len(words) % per_chunk else 0))
        size = max(1, -(-len(words) // n))
        chunks = [" ".join(words[k:k + size]) for k in range(0, len(words), size)]
        step = L / len(chunks)
        for k, ch in enumerate(chunks):
            srt.append(f"{len(srt) + 1}\n{ts(t0 + k * step)} --> {ts(t0 + (k + 1) * step)}\n{ch}\n")
        t0 += L
        parts.append(f"file '{o.name}'")
    (D / "list.txt").write_text("\n".join(parts))
    (D / "subs.srt").write_text("\n".join(srt), encoding="utf-8")
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(D / "list.txt"), "-c", "copy", str(D / "full.mp4")])
    vf = f"subtitles={D}/subs.srt:force_style='{style}'"
    final = f"final_{tag}.mp4"
    if os.path.exists("music.mp3"):
        cmd = ["ffmpeg", "-y", "-i", str(D / "full.mp4"), "-stream_loop", "-1", "-i", "music.mp3",
               "-filter_complex", f"[0:v]{vf}[v];[1:a]volume=0.07[m];[0:a][m]amix=inputs=2:duration=first[a]",
               "-map", "[v]", "-map", "[a]"]
    else:
        cmd = ["ffmpeg", "-y", "-i", str(D / "full.mp4"), "-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", final]
    sh(cmd)
    return final


def ai_art(prompt):
    import io
    from PIL import Image
    from google.genai import types
    names = []
    if os.environ.get("IMAGEMODEL"):
        names.append(os.environ["IMAGEMODEL"])
    try:
        for mo in client.models.list():
            n = mo.name.replace("models/", "")
            acts = getattr(mo, "supported_actions", None) or []
            if "generateContent" in acts and ("image" in n or "nano-banana" in n) and n not in names:
                names.append(n)
    except Exception as e:
        print("list image models failed:", e)
    full = (prompt + ". Cinematic 16:9 YouTube thumbnail background art, ultra detailed, dramatic lighting, "
            "vivid saturated colors, strong focal point on the left side, empty space on the right for a title. "
            "Absolutely no text, no letters, no logos, no watermark.")
    for n in names[:4]:
        try:
            r = client.models.generate_content(
                model=n, contents=full,
                config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]))
            for p in r.candidates[0].content.parts:
                if getattr(p, "inline_data", None) and p.inline_data.data:
                    print("art OK with", n)
                    return Image.open(io.BytesIO(p.inline_data.data)).convert("RGB")
        except Exception as e:
            print("art failed", n, str(e)[:150])
    return None


def make_thumb(title, out="thumb.jpg", art_prompt=None, accent=None):
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageStat, ImageOps
    import arabic_reshaper
    from bidi.algorithm import get_display

    BASIC = ImageFont.Layout.BASIC

    def shape(s):
        return get_display(arabic_reshaper.reshape(s))

    def get_font(size):
        try:
            fp = subprocess.run(["fc-match", "Noto Naskh Arabic:bold", "-f", "%{file}"],
                                capture_output=True, text=True).stdout.strip()
            return ImageFont.truetype(fp, size, layout_engine=BASIC)
        except Exception:
            return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                                      int(size * 0.8), layout_engine=BASIC)

    try:
        h = (accent or "").lstrip("#")
        acc = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)) if len(h) == 6 else (255, 221, 0)
    except Exception:
        acc = (255, 221, 0)

    img = None
    if art_prompt:
        try:
            art = ai_art(art_prompt)
            if art is not None:
                img = ImageOps.fit(art, (1280, 720))
        except Exception as e:
            print("art error:", e)
    if img is None:
        total = dur(LONG / "full.mp4")
        best, best_score = None, -1
        for k in range(8):
            fr = W / f"fr{k}.jpg"
            try:
                sh(["ffmpeg", "-y", "-ss", f"{total * (k + 0.5) / 8:.2f}", "-i", str(LONG / "full.mp4"),
                    "-frames:v", "1", str(fr)])
                im = Image.open(fr).convert("RGB").resize((320, 180))
                sat = ImageStat.Stat(im.convert("HSV")).mean[1]
                con = ImageStat.Stat(im.convert("L")).stddev[0]
                if sat + con > best_score:
                    best, best_score = fr, sat + con
            except Exception:
                pass
        if best is None:
            sh(["ffmpeg", "-y", "-ss", "2", "-i", str(LONG / "full.mp4"), "-frames:v", "1", str(W / "frame.jpg")])
            best = W / "frame.jpg"
        img = Image.open(best).convert("RGB").resize((1280, 720))
        img = ImageEnhance.Color(img).enhance(1.5)
        img = ImageEnhance.Contrast(img).enhance(1.2)

    vig = Image.new("L", (1280, 720), 0)
    ImageDraw.Draw(vig).ellipse([-250, -200, 1530, 920], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(120))
    img = Image.composite(img, Image.new("RGB", (1280, 720), (0, 0, 0)), vig)

    ov = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for y in range(720):
        od.line([(0, y), (1280, y)], fill=(0, 0, 0, int(120 * y / 720)))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")

    dr = ImageDraw.Draw(img)
    title = " ".join(title.split()[:5])
    for fs in (210, 180, 155, 135, 115):
        font = get_font(fs)
        lines, cur = [], ""
        for w_ in title.split():
            t = (cur + " " + w_).strip()
            if dr.textlength(shape(t), font=font) > 1000 and cur:
                lines.append(cur)
                cur = w_
            else:
                cur = t
        lines.append(cur)
        if len(lines) <= 2:
            break
    lines = lines[:3]
    lh = int(fs * 1.15)
    y0 = (720 - len(lines) * lh) // 2 + 40
    xr = 1280 - 85
    glow = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i, ln in enumerate(lines):
        s = shape(ln)
        wd = gd.textlength(s, font=font)
        gd.text((xr - wd, y0 + i * lh), s, font=font, fill=acc + (255,),
                stroke_width=16, stroke_fill=acc + (255,))
    glow = glow.filter(ImageFilter.GaussianBlur(20))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")

    dr = ImageDraw.Draw(img)
    dr.rectangle([1280 - 62, y0 + 10, 1280 - 40, y0 + len(lines) * lh - 10], fill=acc)
    for i, ln in enumerate(lines):
        words = ln.split()
        if i == len(lines) - 1 and len(words) > 1:
            head, tail = " ".join(words[:-1]), words[-1]
        elif i == len(lines) - 1:
            head, tail = "", ln
        else:
            head, tail = ln, ""
        x = xr
        for part, col in ((tail, acc), (head, (255, 255, 255))):
            if not part:
                continue
            s = shape(part)
            wd = dr.textlength(s, font=font)
            dr.text((x - wd, y0 + i * lh), s, font=font, fill=col,
                    stroke_width=8, stroke_fill=(0, 0, 0))
            x -= wd + dr.textlength(" ", font=font)

    bf = get_font(48)
    bs = shape("معلومة علمية")
    bw = dr.textlength(bs, font=bf)
    dr.rounded_rectangle([1280 - 60 - bw - 50, 40, 1280 - 60, 120], radius=18, fill=(230, 30, 30))
    dr.text((1280 - 60 - bw - 25, 48), bs, font=bf, fill=(255, 255, 255))

    img.save(out, "JPEG", quality=92)
    return out


def upload(yt, path, title, description, tags):
    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": "27",
            "defaultLanguage": "ar",
            "defaultAudioLanguage": "ar",
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }
    return yt.videos().insert(part="snippet,status", body=body,
                              media_body=MediaFileUpload(path, chunksize=-1, resumable=True)).execute()


creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                    client_id=os.environ["YTCLIENTID"],
                    client_secret=os.environ["YTCLIENTSECRET"],
                    token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds)

long_path = build_video(d["scenes"], "long", 1280, 720, LONG_STYLE, 6)
desc = d["description"] + "\n\n" + "\n".join(d.get("sources", [])) + "\n\nمقاطع الفيديو: Pixabay"
resp = upload(yt, long_path, d["title"], desc, d.get("tags", [])[:15])
print("long video uploaded:", resp["id"])
try:
    tp = make_thumb(d.get("thumb_text") or d["title"],
                    art_prompt=d.get("thumb_art_prompt"), accent=d.get("thumb_accent"))
    yt.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(tp)).execute()
    print("thumbnail OK")
except Exception as e:
    print("thumbnail failed:", e)

hist.append(d["topic"])
json.dump(hist, open("topics.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

sd = d.get("short")
if sd and sd.get("scenes"):
    try:
        short_path = build_video(sd["scenes"], "short", 1080, 1920, SHORT_STYLE, 4)
        s_title = (sd.get("title") or d["title"])[:88] + " #Shorts"
        s_desc = (sd.get("description") or d["description"]) + "\n\n#Shorts\n\nمقاطع الفيديو: Pixabay"
        s_tags = d.get("tags", [])[:10] + ["Shorts"]
        sr = upload(yt, short_path, s_title, s_desc, s_tags)
        print("short uploaded:", sr["id"])
    except Exception as e:
        print("short failed:", e)
else:
    print("no short in model output")
