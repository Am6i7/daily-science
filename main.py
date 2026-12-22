import os, json, random, subprocess, asyncio, pathlib, requests, re, time
from google import genai
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

VOICE = "ar-SA-HamedNeural"
W = pathlib.Path("work")
W.mkdir(exist_ok=True)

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


srt, t0, parts = [], 0.0, []
for i, sc in enumerate(d["scenes"]):
    a, c, o = W / f"a{i}.mp3", W / f"c{i}.mp4", W / f"s{i}.mp4"
    aw = W / f"a{i}.wav"
    asyncio.run(tts(sc["narration"], a))
    pixabay(sc["visual_query_en"], c)
    sh(["ffmpeg", "-y", "-i", str(a), "-ar", "44100", "-ac", "1", str(aw)])
    L = dur(aw) + 0.7
    sh(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(c), "-i", str(aw), "-t", f"{L:.2f}",
        "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=30,format=yuv420p",
        "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
        "-c:a", "aac", "-ar", "44100", str(o)])
    words = re.sub(r"[\u064B-\u0652\u0670]", "", sc["narration"]).split()
    n = max(1, len(words) // 6 + (1 if len(words) % 6 else 0))
    size = max(1, -(-len(words) // n))
    chunks = [" ".join(words[k:k + size]) for k in range(0, len(words), size)]
    step = L / len(chunks)
    for k, ch in enumerate(chunks):
        srt.append(f"{len(srt) + 1}\n{ts(t0 + k * step)} --> {ts(t0 + (k + 1) * step)}\n{ch}\n")
    t0 += L
    parts.append(f"file '{o.name}'")

(W / "list.txt").write_text("\n".join(parts))
(W / "subs.srt").write_text("\n".join(srt), encoding="utf-8")
sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(W / "list.txt"), "-c", "copy", str(W / "full.mp4")])

style = "FontName=Noto Naskh Arabic,FontSize=20,PrimaryColour=&HFFFFFF&,OutlineColour=&H000000&,Outline=2,Alignment=2,MarginV=40"
vf = f"subtitles={W}/subs.srt:force_style='{style}'"
if os.path.exists("music.mp3"):
    cmd = ["ffmpeg", "-y", "-i", str(W / "full.mp4"), "-stream_loop", "-1", "-i", "music.mp3",
           "-filter_complex", f"[0:v]{vf}[v];[1:a]volume=0.07[m];[0:a][m]amix=inputs=2:duration=first[a]",
           "-map", "[v]", "-map", "[a]"]
else:
    cmd = ["ffmpeg", "-y", "-i", str(W / "full.mp4"), "-vf", vf]
cmd += ["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "final.mp4"]
sh(cmd)


def make_thumb(title, out="thumb.jpg"):
    from PIL import Image, ImageDraw, ImageFont
    import arabic_reshaper
    from bidi.algorithm import get_display
    sh(["ffmpeg", "-y", "-ss", "2", "-i", str(W / "full.mp4"), "-frames:v", "1", str(W / "frame.jpg")])
    img = Image.open(W / "frame.jpg").convert("RGB").resize((1280, 720))
    ov = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for y in range(720):
        od.line([(0, y), (1280, y)], fill=(0, 0, 0, int(190 * y / 720)))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    try:
        fp = subprocess.run(["fc-match", "Noto Naskh Arabic:bold", "-f", "%{file}"],
                            capture_output=True, text=True).stdout.strip()
        font = ImageFont.truetype(fp, 110)
    except Exception:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 90)
    dr = ImageDraw.Draw(img)
    lines, cur = [], ""
    for w_ in title.split():
        t = (cur + " " + w_).strip()
        if dr.textlength(get_display(arabic_reshaper.reshape(t)), font=font) > 1120 and cur:
            lines.append(cur)
            cur = w_
        else:
            cur = t
    lines.append(cur)
    lines = lines[:3]
    y = 700 - len(lines) * 130
    for ln in lines:
        s = get_display(arabic_reshaper.reshape(ln))
        wd = dr.textlength(s, font=font)
        dr.text(((1280 - wd) / 2, y), s, font=font, fill=(255, 221, 0),
                stroke_width=7, stroke_fill=(0, 0, 0))
        y += 130
    img.save(out, "JPEG", quality=90)
    return out


creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                    client_id=os.environ["YTCLIENTID"],
                    client_secret=os.environ["YTCLIENTSECRET"],
                    token_uri="https://oauth2.googleapis.com/token")
yt = build("youtube", "v3", credentials=creds)
body = {
    "snippet": {
        "title": d["title"][:100],
        "description": d["description"] + "\n\n" + "\n".join(d.get("sources", [])) + "\n\nمقاطع الفيديو: Pixabay",
        "tags": d.get("tags", [])[:15],
        "categoryId": "27",
        "defaultLanguage": "ar",
        "defaultAudioLanguage": "ar",
    },
    "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
}
resp = yt.videos().insert(part="snippet,status", body=body,
                          media_body=MediaFileUpload("final.mp4", chunksize=-1, resumable=True)).execute()
try:
    tp = make_thumb(d.get("thumb_text") or d["title"])
    yt.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(tp)).execute()
    print("thumbnail OK")
except Exception as e:
    print("thumbnail failed:", e)

hist.append(d["topic"])
json.dump(hist, open("topics.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
