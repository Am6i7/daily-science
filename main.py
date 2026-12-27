import shutil
from datetime import datetime, timedelta, timezone
import os, json, random, subprocess, asyncio, pathlib, requests, re, time, wave, difflib
from google import genai
import edge_tts
from voice_engine import synthesize_google_msa
from media_qc import ass_style_line, fit_frame_filter, validate_media_file, validate_long_file, validate_short_payload
from publishing import publish_pair
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

VOICE = "ar-SA-HamedNeural"  # الصوت الاحتياطي (edge-tts)
GVOICE = os.environ.get("GEMINIVOICE") or "Charon"
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
W = pathlib.Path("work")
W.mkdir(exist_ok=True)
LONG = W / "long"

# أحجام الترجمة بالبكسل: (حجم الخط، سُمك الحد، البعد عن الأسفل)
LONG_STYLE = (64, 5, 80)
SHORT_STYLE = (128, 9, 500)
FPS = 30
CREDITS = "Pixabay, NASA" + (", Pexels" if os.environ.get("PEXELSKEY") else "")
DRY_RUN = os.environ.get("DRY_RUN") == "true"  # يصنع الفيديو ولا ينشره

# أسلوب مختلف كل يوم حتى لا تبدو الفيديوهات نسخة من قالب واحد
STYLES = [
    "حكاية: اجعل المشاهد يعيش رحلة متسلسلة كأنه داخل الحدث.",
    "لغز: اعرض ظاهرة محيرة، ثم اكشف الأدلة واحدًا بعد آخر حتى الحل.",
    "خرافة أم حقيقة: ابدأ باعتقاد شائع خاطئ، ثم صححه بالدليل.",
    "ماذا لو: انطلق من سؤال افتراضي، وأجب عنه بالعلم الثابت خطوة بخطوة.",
    "عد تنازلي: ثلاث حقائق مترتبة من المدهشة إلى الأكثر إدهاشًا.",
]

hist = json.load(open("topics.json", encoding="utf-8")) if os.path.exists("topics.json") else []
PROMPT = (open("prompt.txt", encoding="utf-8").read()
          .replace("HISTORY", " | ".join(hist[-80:]))
          .replace("NARRATIVE_STYLE", STYLES[len(hist) % len(STYLES)]))


def channel_lessons():
    """يقرأ مشاهدات الفيديوهات السابقة ليميل الكاتب إلى ما ينجح. أي خلل لا يوقف فيديو اليوم."""
    env = os.environ
    suffix = "_EDIT" if env.get("YTREFRESH_EDIT") else ""  # مفتاح التعديل يملك صلاحية القراءة
    try:
        api = build("youtube", "v3", credentials=Credentials(
            None, refresh_token=env["YTREFRESH" + suffix], client_id=env["YTCLIENTID" + suffix],
            client_secret=env["YTCLIENTSECRET" + suffix], token_uri="https://oauth2.googleapis.com/token"))
        mine = api.channels().list(part="contentDetails", mine=True).execute()["items"][0]
        ids = [i["contentDetails"]["videoId"] for i in api.playlistItems().list(
            part="contentDetails", playlistId=mine["contentDetails"]["relatedPlaylists"]["uploads"],
            maxResults=50).execute()["items"]]
        videos = api.videos().list(part="snippet,statistics,status", id=",".join(ids)).execute()["items"]
    except Exception as e:
        print("channel stats skipped:", type(e).__name__, str(e)[:150])
        return ""
    now = datetime.now(timezone.utc)
    groups = {"الفيديوهات الطويلة": [], "الـShorts": []}
    for v in videos:
        age = (now - datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))).total_seconds() / 86400
        # نتجاهل غير المنشور وما لم يمر عليه يوم، فأرقامه لا تقارن
        if v["status"].get("privacyStatus") != "public" or age < 1:
            continue
        title = v["snippet"]["title"]
        kind = "الـShorts" if "#Shorts" in title else "الفيديوهات الطويلة"
        views = int(v.get("statistics", {}).get("viewCount", 0))
        # معدل المشاهدات اليومي يخفف انحياز الفيديوهات القديمة التي تراكمت لها مشاهدات أكثر.
        views_per_day = views / max(age, 1.0)
        groups[kind].append((views_per_day, views, title.replace("#Shorts", "").strip()))
    lines = []
    for kind, rows in groups.items():
        if len(rows) < 4:  # عينة أصغر من هذا لا تدل على شيء
            continue
        rows.sort(key=lambda item: item[0], reverse=True)
        k = min(3, len(rows) // 2)
        lines.append(f"{kind} الأعلى في معدل المشاهدة اليومي: " + " | ".join(
            f"{t} ({views} مشاهدة؛ نحو {rate:.1f}/يوم)" for rate, views, t in rows[:k]))
        lines.append(f"{kind} الأقل في معدل المشاهدة اليومي: " + " | ".join(
            f"{t} ({views} مشاهدة؛ نحو {rate:.1f}/يوم)" for rate, views, t in rows[-k:]))
    if not lines:
        print("channel stats: not enough videos yet")
        return ""
    print("channel stats used:", len(videos), "videos")
    return ("\n\n## أداء القناة (العناوين وعدد المشاهدات)\n" + "\n".join(lines)
            + "\nاستفد من نوع المواضيع وأسلوب العناوين الأكثر مشاهدة في اختيارك، دون تكرار أي موضوع سابق، "
              "ودون مبالغة أو تضحية بالدقة العلمية. العينة صغيرة، فاعتبرها إشارة لا قاعدة.")


PROMPT += channel_lessons()


def sh(a):
    r = subprocess.run(a, capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"{a[0]} failed: {r.stderr[-1500:]}")


def retry(fn, tries=4, wait=5):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            if i == tries - 1:
                raise
            print("retry", i + 1, type(e).__name__)
            time.sleep(wait * (i + 1))


def dur(p):
    o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True, check=True)
    return float(o.stdout.strip())


client = genai.Client(api_key=os.environ["GEMINIAPIKEY"])


def candidate_models():
    first = os.environ.get("GEMINIMODEL") or "gemini-helium"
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
    backups = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]  # إن تعذر الأول أو نفدت حصته
    return list(dict.fromkeys([first] + backups + out[:8]))


def check(x):
    """يرفض المحتوى الناقص قبل بدء الرندر أو رفع أي فيديو."""
    for k in ("title", "description", "topic", "scenes"):
        if not x.get(k):
            raise ValueError(f"missing field: {k}")
    for sc in x["scenes"]:
        if not sc.get("narration", "").strip() or not sc.get("visual_query_en"):
            raise ValueError("incomplete scene")
    short = x.get("short") or {}
    if not short.get("scenes"):
        raise ValueError("missing Short: both daily formats are required")
    validate_short_payload(short)
    return x


def duplicate_of(x, model):
    """يعيد الموضوع السابق إن كانت فكرة الفيديو مكررة ولو بصياغة مختلفة، وإلا None."""
    if not hist:
        return None
    if x["topic"].strip() in hist:
        return x["topic"].strip()
    q = ("هل الفكرة العلمية الأساسية للموضوع الجديد هي نفسها فكرة أحد المواضيع السابقة ولو اختلفت الصياغة؟ "
         "اشتراك المجال وحده (مثل: الفضاء) ليس تكرارًا. "
         'أخرج JSON فقط: {"duplicate": "نص الموضوع السابق المطابق، أو فارغ"}\n'
         f'الموضوع الجديد: {x["topic"]} — {x["title"]}\nالمواضيع السابقة: ' + " | ".join(hist[-80:]))
    try:
        r = client.models.generate_content(
            model=model, contents=q, config={"response_mime_type": "application/json"})
        return str(json.loads(r.text).get("duplicate") or "").strip() or None
    except Exception as e:
        print("duplicate check skipped:", str(e)[:150])
        return None


d = None
rejected = 0
cands = candidate_models()
print("models to try:", cands)
for rnd in range(4):
    for m in list(cands):
        try:
            r = client.models.generate_content(
                model=m,
                contents=PROMPT,
                config={"response_mime_type": "application/json"},
            )
            x = check(json.loads(r.text))
            old = duplicate_of(x, m) if rejected < 2 else None  # لا نضيّع فيديو اليوم
            if old:
                rejected += 1
                print("duplicate topic:", x["topic"], "~", old)
                PROMPT += f'\n\nمرفوض لأنه مكرر: "{x["topic"]}". اختر فكرة مختلفة تمامًا من مجال آخر.'
                continue
            d = x
            print("OK with", m)
            break
        except Exception as e:
            print("round", rnd + 1, m, "failed:", str(e)[:150])
            if "NOT_FOUND" in str(e):
                cands.remove(m)
            else:
                time.sleep(10)
    if d is not None:
        break
    time.sleep(60 * (rnd + 1))
if d is None:
    raise RuntimeError("Gemini failed on all models")


REVIEW = """أنت مدقق علمي ومحرر صارم. راجع سيناريو الفيديو التالي (JSON):
1. صحح أي معلومة خاطئة، واحذف أي رقم أو ادعاء غير متأكد منه.
2. احذف المبالغات مثل: أكبر، أول، الوحيد، دائمًا، إلا إن كانت ثابتة علميًا. وتأكد أن visual_query_en يطابق ما يقال في مشهده.
3. قوِّ الجملة الأولى في الفيديو الأساسي وفي الـShort دون مبالغة أو كذب.
4. احذف الحشو والتكرار، مع الحفاظ على عدد المشاهد وطول السرد تقريبًا.
5. أبقِ السرد مشكلًا تشكيلًا كاملًا، وأبقِ كل الحقول.
6. تأكد أن title_en و title_es و title_pt (في الفيديو والـShort) تطابق معنى title العربي تمامًا، وصححها إن اختلفت أو إن غيّرت العنوان العربي.
أخرج JSON فقط بالشكل نفسه.

"""


def review(draft, model):
    """مراجعة ثانية. عند أي خلل نبقي المسودة الأصلية."""
    def words(scenes):
        return sum(len(x["narration"].split()) for x in scenes)

    models = list(dict.fromkeys([model, "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"]))
    for attempt, name in enumerate(models + models):
        try:
            r = client.models.generate_content(
                model=name,
                contents=REVIEW + json.dumps(draft, ensure_ascii=False),
                config={"response_mime_type": "application/json"},
            )
            new = check(json.loads(r.text))
            if words(new["scenes"]) < 0.75 * words(draft["scenes"]):
                raise ValueError("review shortened the script too much")
            old_short, new_short = draft.get("short") or {}, new.get("short") or {}
            if old_short.get("scenes"):
                sc = new_short.get("scenes") or []
                if not sc or not all(x.get("narration") and x.get("visual_query_en") for x in sc):
                    raise ValueError("review broke the short")
            print("review OK with", name)
            return {**draft, **new, "short": {**old_short, **new_short}}
        except Exception as e:
            print("review failed", name, str(e)[:150])
            time.sleep(15 * (attempt % len(models) + 1))
    print("review skipped: all models failed")
    return draft


d = review(d, m)
used_clips = set()
verified = []  # لقطات شاهدها النموذج وقبلها، نعيد استعمالها بدل لقطة لا علاقة لها
searches = {}
uses = {}  # كم مرة ظهرت كل لقطة، حتى لا تتكرر الثواني نفسها
checks_failed = []  # إن تعطل الفحص مرتين نوقفه حتى لا يتأخر النشر


def pexels_videos(query):
    """لقطات Pexels بشكل نتائج Pixabay نفسه. تعمل فقط إن أضيف مفتاح PEXELSKEY."""
    key = os.environ.get("PEXELSKEY")
    if not key:
        return []
    try:
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key},
                         params={"query": query[:100], "per_page": 30}, timeout=30)
        if not r.ok:
            print("pexels HTTP", r.status_code)
            return []
        out = []
        for v in r.json().get("videos", []):
            files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4"
                     and max(f.get("width") or 9999, f.get("height") or 9999) <= 1920]
            if not files or v.get("duration", 0) < 4:
                continue
            best = max(files, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0))
            # رابط الصفحة يحمل وصف اللقطة: .../video/a-satellite-in-space-123/
            words = v.get("url", "").rstrip("/").split("/")[-1].replace("-", " ")
            out.append({"id": f"px{v['id']}", "duration": v["duration"], "tags": words,
                        "videos": {"medium": {"url": best["link"], "width": best.get("width"),
                                              "thumbnail": v.get("image")}}})
        return out
    except Exception as e:
        print("pexels failed:", type(e).__name__)
        return []


SPACE = {"space", "satellite", "planet", "galaxy", "star", "stars", "sun", "moon", "earth", "mars", "jupiter",
         "saturn", "neptune", "uranus", "venus", "mercury", "nebula", "comet", "asteroid", "astronaut",
         "rocket", "telescope", "orbit", "universe", "aurora"}


def nasa_photos(q):
    """صور NASA للمواضيع الفضائية، بشكل نتائج Pixabay نفسه. لا تحتاج مفتاحًا."""
    if not SPACE & set(q.lower().split()):
        return []
    try:
        r = requests.get("https://images-api.nasa.gov/search",
                         params={"q": q[:100], "media_type": "image", "page_size": 12}, timeout=30)
        if not r.ok:
            print("nasa HTTP", r.status_code)
            return []
        out = []
        for item in r.json()["collection"]["items"]:
            data, links = item["data"][0], item.get("links") or []
            thumb = next((x["href"] for x in links if x.get("href", "").endswith("~thumb.jpg")), None)
            if thumb:
                out.append({"id": "nasa-" + data["nasa_id"], "tags": ", ".join(data.get("keywords") or []),
                            "previewURL": thumb.replace(" ", "%20"),
                            "largeImageURL": thumb.replace(" ", "%20").replace("~thumb.jpg", "~medium.jpg")})
        return out
    except Exception as e:
        print("nasa failed:", type(e).__name__)
        return []


def find_videos(query, kind):
    if (query, kind) not in searches:
        def search():
            r = requests.get("https://pixabay.com/api/videos/",
                             params={"key": os.environ["PIXABAYKEY"], "q": query[:100],
                                     "per_page": 50, "safesearch": "true", "video_type": kind},
                             timeout=30)
            if not r.ok:  # لا نطبع الرابط لأنه يحتوي المفتاح
                raise RuntimeError(f"pixabay HTTP {r.status_code}")
            return r.json().get("hits", [])

        found = [h for h in retry(search) if h.get("duration", 0) >= 4]
        if kind == "film":  # مرة واحدة لكل عبارة بحث
            found += pexels_videos(query)
        searches[(query, kind)] = found
    return searches[(query, kind)]


def ask_keep(groups, subject, say, q, final=False):
    """groups: صور كل لقطة. يعيد أرقام اللقطات المناسبة (الأفضل أولًا)، أو None إن تعذر الفحص."""
    if not groups:
        return []
    if len(checks_failed) >= 2:
        return None
    try:
        from google.genai import types
        what = ("Each clip is shown as several frames taken from the exact seconds and crop the viewer will see. "
                "Keep a clip only if the right thing is clearly visible in every frame, not cut off by the crop."
                if final else "Each clip is shown as one preview frame.")
        parts = [f"You pick stock footage for a science video. Main subject of the whole video: {subject}. "
                 f"The narrator says in this scene (Arabic): {say}\nIntended shot: {q}\n{what}\n"
                 "A clip fits only if a viewer would agree: it clearly shows the main subject, or it shows exactly "
                 "the thing this sentence talks about. Never keep a different animal or a different object in "
                 "place of the main subject. Reject blurry or very dark clips, text, logos and green screen. "
                 'Reply with JSON only: {"keep": [clip numbers, best first]} (empty list if none fits).']
        for i, pics in enumerate(groups):
            parts.append(f"Clip {i}:")
            parts += [types.Part.from_bytes(data=pic, mime_type="image/jpeg") for pic in pics]
        for attempt, model in enumerate(["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", m]):
            try:
                r = client.models.generate_content(model=model, contents=parts,
                                                   config={"response_mime_type": "application/json"})
                keep = [int(k) for k in json.loads(r.text)["keep"]]
                return [i for i in dict.fromkeys(keep) if 0 <= i < len(groups)]
            except Exception as e:
                print("clip check failed", model, str(e)[:100])
                time.sleep(10 * (attempt + 1))
    except Exception as e:
        print("clip check skipped:", str(e)[:120])
    checks_failed.append(1)
    return None


def preview(h):
    for k in ("tiny", "small", "medium"):
        link = h["videos"].get(k, {}).get("thumbnail")
        if link:
            try:
                r = requests.get(link, timeout=60)
                if r.ok:
                    return r.content
            except Exception:
                pass
    return None


def segment(h):
    """ينزّل اللقطة ويقص منها ثواني لم تُعرض من قبل."""
    cache = W / "clips"
    cache.mkdir(exist_ok=True)
    raw = cache / f"{h['id']}.mp4"
    if not raw.exists():
        v = h["videos"]
        link = next(v[k]["url"] for k in ("large", "medium", "small", "tiny") if v.get(k, {}).get("url")
                    and (k != "large" or v[k].get("width", 9999) <= 1920))

        def download():
            r = requests.get(link, timeout=120)
            r.raise_for_status()
            raw.write_bytes(r.content)

        retry(download)
    start = uses.get(h["id"], 0) * 5.0
    if start + 4 > h.get("duration", 0):
        start = 0.0
    seg = cache / f"{h['id']}_{int(start)}.mp4"
    sh(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-i", str(raw), "-t", "6", "-an",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", str(seg)])
    return seg


def frames_of(seg, vertical):
    """صور من المقطع بالقص نفسه الذي سيظهر به في الفيديو."""
    w, h = (360, 640) if vertical else (640, 360)
    pics = []
    for k, t in enumerate((0.2, 1.8, 3.4)):
        f = seg.with_name(f"{seg.stem}_{w}_{k}.jpg")
        try:
            sh(["ffmpeg", "-y", "-ss", str(t), "-i", str(seg), "-frames:v", "1",
                "-vf", fit_frame_filter(w, h, FPS, enhance=False), str(f)])
            pics.append(f.read_bytes())
        except Exception:
            pass
    return pics


photos = {True: {}, False: {}}  # صور منفصلة لكل موضوع ولكل اتجاه
used_photos = {True: set(), False: set()}
MAX_PHOTOS = 8


def photo_segment(subject, vertical):
    """لا يعيد استخدام صورة من موضوع مختلف إذا تعذر العثور على صورة جديدة."""
    key = re.sub(r"[^a-z0-9]+", "_", str(subject).lower()).strip("_")[:36] or "subject"
    made = photos[vertical].setdefault(key, [])
    photo = None
    if len(made) < MAX_PHOTOS:
        try:
            photo = pixabay_photo(subject, vertical=vertical, subject=subject, skip=used_photos[vertical])
        except Exception as e:
            print("photo fallback failed:", str(e)[:100])
    if photo is None:
        return random.choice(made) if made else None
    index = len(made)
    source = W / f"photo_{int(vertical)}_{key}_{index}.jpg"
    seg = W / f"photo_{int(vertical)}_{key}_{index}.mp4"
    photo.save(source, quality=95)
    sh(["ffmpeg", "-y", "-loop", "1", "-i", str(source), "-t", "6", "-r", str(FPS),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
        "-c:v", "libx264", "-preset", "ultrafast", str(seg)])
    made.append(seg)
    return seg


def pixabay(q, outs, vertical=False, say=""):
    """يضع لقطة في كل مسار من outs. لا تُقبل لقطة إلا إن أظهرت موضوع الفيديو أو ما يقال في المشهد."""
    subject = (d.get("subject_en") or d.get("thumb_query_en") or q).strip()

    def stems(text):
        return {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", text.lower())}

    def score(h):
        tags = stems(h.get("tags", ""))
        return 2 * len(tags & stems(q)) + 3 * len(tags & stems(subject))

    def best(queries, limit, skip):
        found = {}
        for query, kind in queries:
            for h in find_videos(query, kind):
                if h["id"] not in skip:
                    found.setdefault(h["id"], h)
        return sorted(found.values(), key=score, reverse=True)[:limit]

    def cut(h):
        try:
            return segment(h)
        except Exception as e:
            print("clip download failed:", str(e)[:100])
            return None

    # الفحص الأول على صور المعاينة: مرشحون من وصف المشهد ومن موضوع الفيديو نفسه
    own = best([(q, "film"), (q, "all")], 8, used_clips)
    main = best([(subject, "film"), (subject, "all")], 16 - len(own), used_clips | {h["id"] for h in own})
    need = len(outs)
    shown = [(h, pic) for h in own + main if (pic := preview(h))]
    keep = ask_keep([[pic] for _, pic in shown], subject, say, q) if shown else None
    if keep is None:  # تعذر الفحص: لا نقبل إلا لقطة وسومها تحمل موضوع الفيديو
        short_list = [h for h in own + main if stems(subject) <= stems(h.get("tags", ""))]
    else:
        short_list = [shown[i][0] for i in keep]

    # الفحص الثاني على الثواني التي ستظهر فعلًا
    ready = [(h, seg) for h in short_list[:need + 3] if (seg := cut(h))]
    final = None
    if keep is not None:
        final = ask_keep([frames_of(seg, vertical) for _, seg in ready], subject, say, q, final=True)
    chosen = ready[:need] if final is None else [ready[i] for i in final][:need]
    print(f"clips '{q}': checked {len(shown)}, preview ok {len(short_list)}, "
          f"final ok {len(chosen)}, need {need}")
    verified.extend(h for h, _ in chosen if h["id"] not in {v["id"] for v in verified})

    if len(chosen) < need:  # لقطات مقبولة من مشاهد سابقة، بثوانٍ مختلفة
        spare = [h for h in verified if h["id"] not in {x["id"] for x, _ in chosen}]
        for h in random.sample(spare, min(need - len(chosen), len(spare))):
            if seg := cut(h):
                chosen.append((h, seg))
    for h, _ in chosen:
        used_clips.add(h["id"])
        uses[h["id"]] = uses.get(h["id"], 0) + 1
    segs = [seg for _, seg in chosen]
    added = 0
    while len(segs) < need:
        try:
            photo = photo_segment(subject, vertical)
        except Exception as e:
            print("photo fallback failed:", str(e)[:100])
            break
        if photo is None or photo in segs:
            break
        segs.append(photo)
        added += 1
    if added:
        print(f"clips: added {added} photos of", subject)
    if not segs:
        raise RuntimeError("no verified clip or subject-matched photo fallback is available")

    for i, out in enumerate(outs):
        shutil.copy(segs[i % len(segs)], out)


async def tts(t, p):
    """يولّد الصوت ويعيد توقيت كل كلمة (بالثواني) لمزامنة الترجمة."""
    words = []
    com = edge_tts.Communicate(t, VOICE, rate="-10%", boundary="WordBoundary")
    with open(p, "wb") as f:
        async for c in com.stream():
            if c["type"] == "audio":
                f.write(c["data"])
            elif c["type"] == "WordBoundary":
                start = c["offset"] / 1e7
                words.append((start, start + c["duration"] / 1e7, c["text"]))
    return words


def fill(words, times, length):
    """يكمل توقيت الكلمات المجهولة حسب طولها بين أقرب كلمتين معروفتين."""
    out, i = [], 0
    while i < len(words):
        if times[i]:
            start = max(times[i][0], out[-1][0] if out else 0.0)
            out.append((start, max(times[i][1], start), words[i]))
            i += 1
            continue
        j = i
        while j < len(words) and not times[j]:
            j += 1
        a = out[-1][1] if out else 0.0
        b = max(a, times[j][0] if j < len(words) else length)
        total, pos = sum(map(len, words[i:j])), 0
        for w in words[i:j]:
            out.append((a + (b - a) * pos / total, a + (b - a) * (pos + len(w)) / total, w))
            pos += len(w)
        i = j
    return out


def norm(w):
    w = re.sub(r"[\u064B-\u0652\u0670\u0640]|[^\w]", "", w)
    return w.translate(str.maketrans("أإآةى", "اااهي"))


whisper = None


def align(wav, text, length):
    """توقيت كل كلمة في التسجيل. المعروض هو نصنا، وWhisper للتوقيت فقط."""
    global whisper
    words = text.split()
    times = [None] * len(words)
    try:
        if whisper is None:
            from faster_whisper import WhisperModel
            whisper = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _ = whisper.transcribe(str(wav), language="ar", word_timestamps=True)
        heard = [w for seg in segments for w in seg.words]
        match = difflib.SequenceMatcher(None, [norm(w) for w in words], [norm(h.word) for h in heard],
                                        autojunk=False)
        for a, b, n in match.get_matching_blocks():
            for k in range(n):
                times[a + k] = (heard[b + k].start, heard[b + k].end)
        print(f"aligned {sum(map(bool, times))}/{len(words)} words")
    except Exception as e:
        print("align failed:", str(e)[:150])
    return fill(words, times, length), sum(map(bool, times))


tts_client = None


def gemini_tts(text, path, model):
    global tts_client
    if tts_client is None:  # نماذج الصوت تحتاج إصدار v1beta
        tts_client = genai.Client(api_key=os.environ["GEMINIAPIKEY"], http_options={"api_version": "v1beta"})

    def call():
        r = tts_client.models.generate_content(
            model=model,
            contents=text,
            config={"response_modalities": ["AUDIO"], "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": GVOICE}}}},
        )
        return r.candidates[0].content.parts[0].inline_data.data

    data = retry(call, tries=4, wait=20)  # ينتظر إن بلغنا حد الطلبات في الدقيقة
    if data[:4] == b"RIFF":
        path.write_bytes(data)
    else:  # صوت خام 24kHz
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(24000)
            f.writeframes(data)


def to_wav(src, out):
    sh(["ffmpeg", "-y", "-i", str(src), "-ar", "44100", "-ac", "1", str(out)])
    return dur(out)


def silent_gaps(path, limit=2.5):
    """مدد الفراغات الصامتة الأطول من limit ثانية داخل التسجيل."""
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=noise=-40dB:d={limit}",
                        "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg silence detection failed for {pathlib.Path(path).name}")
    return re.findall(r"silence_duration: ([\d.]+)", r.stderr)


gemini_voice = os.environ.get("VOICEENGINE") != "edge"


def whole_narration(scenes, D, provider="gemini", model=None):
    """يولّد التعليق كاملاً بمحرك واحد، ثم يقسمه على المشاهد لضبط الاستمرارية."""
    # المسافة الواحدة تحافظ على تدفق السرد ولا تفرض فواصل فقرات طويلة بين المشاهد.
    text = " ".join(sc["narration"].strip() for sc in scenes)
    raw, full = D / f"{provider}.wav", D / f"{provider}44.wav"
    if provider == "google":
        synthesize_google_msa(text, raw)
    else:
        gemini_tts(text, raw, model)
    length = to_wav(raw, full)
    gaps = silent_gaps(full, limit=2.5)
    if gaps:  # نرفض الصمت غير الطبيعي الطويل داخل التسجيل، لا الوقفات القصيرة الطبيعية.
        raise ValueError(f"long silent gap in audio: {', '.join(gaps)}s")
    total = len(text.split())
    if not 0.15 < length / total < 1.5:  # تسجيل مبتور أو فيه كلام زائد
        raise ValueError(f"suspicious audio length {length:.1f}s")
    timed, matched = align(full, text, length)
    if matched < 0.6 * total:  # لا نقسّم على توقيت غير موثوق
        raise ValueError(f"cannot split audio: matched {matched}/{total}")

    counts = [len(sc["narration"].split()) for sc in scenes]
    cuts, k = [0.0], 0
    for n in counts[:-1]:  # القطع في منتصف السكتة بين مشهدين
        k += n
        cuts.append((timed[k - 1][1] + timed[k][0]) / 2)
    cuts.append(length)

    out, k = [], 0
    for i, n in enumerate(counts):
        a, b = cuts[i], cuts[i + 1]
        if b - a < 1:
            raise ValueError("bad scene split")
        wav = D / f"v{i}.wav"
        sh(["ffmpeg", "-y", "-i", str(full), "-ss", f"{a:.3f}", "-to", f"{b:.3f}", str(wav)])
        out.append((wav, [(max(0.0, x - a), max(0.0, min(y, b) - a), w) for x, y, w in timed[k:k + n]]))
        k += n
    return out


def narrate(scenes, D):
    """Priority: Google Chirp 3 HD Modern Standard Arabic, then Gemini, then Edge."""
    engine = (os.environ.get("VOICEENGINE") or "google").strip().lower()
    if engine in ("auto", "google", "google_msa"):
        for attempt in (1, 2):
            try:
                out = whole_narration(scenes, D, provider="google")
                print("voice: Google Cloud Chirp 3 HD", os.environ.get("GOOGLE_TTS_VOICE") or "ar-XA-Chirp3-HD-Orus",
                      "(Modern Standard Arabic)")
                return out
            except Exception as e:
                print("Google MSA voice failed", f"attempt {attempt}/2:", str(e)[:180])
                if attempt == 1 and isinstance(e, ValueError):
                    continue
                break
    if engine != "edge":
        for model in TTS_MODELS:
            for attempt in (1, 2):
                try:
                    out = whole_narration(scenes, D, provider="gemini", model=model)
                    print("voice: Gemini fallback", model, f"(attempt {attempt}/2)")
                    return out
                except Exception as e:
                    print("Gemini voice failed", model, f"attempt {attempt}/2:", str(e)[:150])
                    if not isinstance(e, ValueError):
                        break
    out = []
    for i, sc in enumerate(scenes):
        a, wav = D / f"a{i}.mp3", D / f"v{i}.wav"
        timed = retry(lambda: asyncio.run(tts(sc["narration"], a)))
        length = to_wav(a, wav)
        words = sc["narration"].split()
        out.append((wav, timed or fill(words, [None] * len(words), length)))
    print("voice: Edge TTS fallback")
    return out


def ts(s):
    cs = round(s * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def clean_word(x):
    return re.sub(r"[\u064B-\u0652\u0670{}\\]", "", x)


def ass_file(path, events, w, h, style):
    size, outline, margin = style
    fmt = ("Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,"
           "BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding")
    head = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]", fmt,
        "Style: " + ass_style_line("Sub", size, "&H00FFFFFF", outline, 2, 2, margin),
        "Style: " + ass_style_line("Hook", int(size * 1.35), "&H0000DDFF", outline + 2, 8, 8, 260), "",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    body = [f"Dialogue: 0,{ts(a)},{ts(b)},{st},,0,0,0,,{text}" for a, b, st, text in events]
    path.write_text("\n".join(head + body) + "\n", encoding="utf-8")


def karaoke(timed, t0, length, per_chunk):
    """سطر قصير، والكلمة المنطوقة الآن باللون الأصفر."""
    events = []
    groups = [timed[k:k + per_chunk] for k in range(0, len(timed), per_chunk)]
    for k, g in enumerate(groups):
        end = groups[k + 1][0][0] if k + 1 < len(groups) else min(g[-1][1] + 0.3, length)
        words = [clean_word(x[2]) for x in g]
        for i in range(len(g)):
            a = g[i][0] if (i or k) else 0.0
            b = g[i + 1][0] if i + 1 < len(g) else end
            if b <= a:
                continue
            line = " ".join("{\\c&H00DDFF&}" + w + "{\\c&HFFFFFF&}" if j == i else w
                            for j, w in enumerate(words))
            events.append((t0 + a, t0 + b, "Sub", line))
    return events


def build_video(scenes, tag, w, h, style, per_chunk, cut, hook=None):
    D = W / tag
    D.mkdir(exist_ok=True)
    events, starts, videos, audios, t0 = [], [], [], [], 0.0
    voice_segments = narrate(scenes, D)
    if len(voice_segments) != len(scenes):
        raise RuntimeError(f"voice segment count mismatch: {len(voice_segments)} for {len(scenes)} scenes")
    for i, (sc, (raw, timed)) in enumerate(zip(scenes, voice_segments)):
        aw = D / f"p{i}.wav"
        voice = dur(raw)
        # شاشة النهاية 6 ثوانٍ على الأقل، لتتسع لزر الاشتراك الذي يضاف من يوتيوب
        frames = int(max(voice + 0.18, 6 if sc.get("outro") else 0) * FPS) + 1
        L = frames / FPS
        # صمت قصير في نهاية المشهد، بطول يطابق إطارات الصورة تمامًا
        sh(["ffmpeg", "-y", "-i", str(raw), "-af", "apad", "-t", f"{L:.5f}", str(aw)])
        audios.append(f"file '{aw.name}'")

        n = max(1, round(L / cut))
        clips = [D / f"c{i}_{j}.mp4" for j in range(n)]
        pixabay(sc["visual_query_en"], clips, vertical=h > w, say=sc["narration"])
        for j, c in enumerate(clips):
            o = D / f"s{i}_{j}.mp4"
            count = frames * (j + 1) // n - frames * j // n
            # احفظ إطار المشهد كاملاً؛ الخلفية المموهة تملأ المساحة الزائدة دون قصّ المشهد الأساسي.
            sh(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(c), "-an",
                "-vf", fit_frame_filter(w, h, FPS),
                "-frames:v", str(count), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(o)])
            videos.append(f"file '{o.name}'")

        events += karaoke(timed, t0, L, per_chunk)
        if sc.get("outro"):
            events.append((t0, t0 + L, "Hook", "اشترك وفعّل الجرس"))
        starts.append(t0)
        t0 += L

    if hook:
        events.append((0.0, min(2.5, t0), "Hook", clean_word(hook)))
    (D / "videos.txt").write_text("\n".join(videos))
    (D / "audios.txt").write_text("\n".join(audios))
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(D / "videos.txt"), "-c", "copy", str(D / "full.mp4")])
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(D / "audios.txt"),
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "1", str(D / "voice.wav")])
    ass_file(D / "subs.ass", events, w, h, style)

    final = f"final_{tag}.mp4"
    cmd = ["ffmpeg", "-y", "-i", str(D / "full.mp4"), "-i", str(D / "voice.wav")]
    loud = "loudnorm=I=-14:TP=-1.5:LRA=11"
    if os.path.exists("music.mp3"):
        cmd += ["-stream_loop", "-1", "-i", "music.mp3"]
        audio = f"[2:a]volume=0.07[m];[1:a][m]amix=inputs=2:duration=first:normalize=0,{loud}[a]"
    else:
        audio = f"[1:a]{loud}[a]"
    # لا نضيف شريط تقدم أعلى الفيديو؛ نُبقي الصورة والترجمة فقط.
    # المقاطع أصبحت مسبقاً بالمقاس الصحيح وبكامل المشهد؛ لا نعيد قصّها هنا.
    video = f"[0:v]setsar=1,ass={D}/subs.ass[v]"
    cmd += ["-filter_complex", f"{video};{audio}", "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-r", str(FPS), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-ar", "44100", "-movflags", "+faststart", final]
    sh(cmd)
    return final, starts, t0


def chapters(scenes, starts, total):
    """فصول يوتيوب: تبدأ من الصفر، ثلاثة على الأقل، وكل فصل 10 ثوانٍ فأكثر."""
    marks = []
    for sc, t in zip(scenes, starts):
        name = str(sc.get("chapter") or "").strip()
        if name and (not marks or t - marks[-1][0] >= 10) and total - t >= 10:
            marks.append((t if marks else 0, name))
    if len(marks) < 3:
        return ""
    return "\n\n" + "\n".join(f"{int(t) // 60:02d}:{int(t) % 60:02d} {n}" for t, n in marks)


def ai_art(prompt, vertical=False):
    # Quota exhaustion is a process-wide circuit breaker; thumbnails fall back to verified photos/video frames.
    if getattr(ai_art, "_quota_exhausted", False):
        print("image generation quota unavailable; using photo fallback")
        return None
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
    names.sort(key=lambda n: ("pro" in n, "lite" not in n))
    layout = ("Portrait 9:16 YouTube Shorts thumbnail background. Keep the upper third dark, clean, "
               "and uncluttered for an Arabic title; place one large recognizable subject in the middle-lower area. "
               if vertical else
               "Landscape 16:9 YouTube thumbnail background. Keep the upper third dark, clean, and uncluttered "
               "for an Arabic title; place one large recognizable subject in the lower center.")
    full = (prompt + ". " + layout + " Cinematic, scientifically plausible, ultra detailed, dramatic lighting, "
            "clear focal point, high contrast. Absolutely no text, letters, numbers, logos, captions, or watermark.")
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
            message = str(e)
            print("art failed", n, message[:150])
            lowered = message.lower()
            if any(marker in lowered for marker in ("429", "resource_exhausted", "quota", "rate limit")):
                ai_art._quota_exhausted = True
                print("image quota exhausted; switching to photo fallback for this run")
                break
    return None


def best_photo(hits, subject):
    """يعرض الصور المرشحة على Gemini ليختار أنسبها للموضوع. عند أي خلل نأخذ الأولى."""
    try:
        from google.genai import types
        hits = hits[:6]
        parts = ["Topic of a science video (Arabic): " + subject
                 + ". Which photo works best as its thumbnail background? It must clearly show the main "
                   "thing the topic names, large and close up, on a simple uncluttered background that stays "
                 "readable on a small phone screen, without text, green screen or unrelated objects. "
                   'Reply with JSON only: {"best": number, starting at 0}']
        for h in hits:
            pic = requests.get(h["previewURL"], timeout=60)
            pic.raise_for_status()
            parts.append(types.Part.from_bytes(data=pic.content, mime_type="image/jpeg"))
        for model in dict.fromkeys(["gemini-3.5-flash-lite", m]):  # بديل عند ازدحام النموذج
            try:
                r = client.models.generate_content(model=model, contents=parts,
                                                   config={"response_mime_type": "application/json"})
                return hits[int(json.loads(r.text)["best"])]
            except Exception as e:
                print("photo pick failed", model, str(e)[:100])
        return hits[0]
    except Exception as e:
        print("photo pick skipped:", str(e)[:120])
        return hits[0]


def pixabay_photo(q, vertical=False, subject=None, skip=None):
    import io
    from PIL import Image
    r = requests.get("https://pixabay.com/api/",
                     params={"key": os.environ["PIXABAYKEY"], "q": q[:100], "image_type": "photo",
                             "orientation": "vertical" if vertical else "horizontal",
                             "min_width": 720 if vertical else 1280, "per_page": 20,
                             "safesearch": "true"}, timeout=30)
    if not r.ok:
        raise RuntimeError(f"pixabay HTTP {r.status_code}")
    wanted = {w.rstrip("s") for w in q.lower().split()}

    def score(h):  # تطابق وسوم الصورة مع كلمات البحث
        return len(wanted & {w.strip().rstrip("s") for w in h.get("tags", "").lower().replace(",", " ").split()})

    hits = sorted(r.json().get("hits", []), key=score, reverse=True)
    nasa = sorted(nasa_photos(q), key=score, reverse=True)
    if nasa:  # نخلطها مع Pixabay ليختار النموذج الأنسب
        hits = [h for pair in zip(nasa, hits) for h in pair] + nasa[len(hits):] + hits[len(nasa):]
    if skip is not None:
        hits = [h for h in hits if h.get("id") not in skip]
    if not hits:
        return None
    chosen = best_photo(hits, subject or q)
    if skip is not None:
        skip.add(chosen.get("id"))
    url = chosen["largeImageURL"]
    for attempt in range(4):
        pic = requests.get(url, timeout=60)
        if pic.status_code != 429 or attempt == 3:
            break
        print("pixabay busy, waiting")
        time.sleep(40 * (attempt + 1))
    if not pic.ok and str(chosen.get("id", "")).startswith("nasa-"):  # بعض صور NASA بلا حجم متوسط
        for size in ("~large.jpg", "~orig.jpg"):
            pic = requests.get(url.replace("~medium.jpg", size), timeout=60)
            if pic.ok:
                break
    pic.raise_for_status()
    return Image.open(io.BytesIO(pic.content)).convert("RGB")


def make_thumb(title, out="thumb.jpg", art_prompt=None, accent=None, photo_query=None,
               vertical=False, subject=None, video_path=None, allow_video_frame_fallback=True):
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageStat, ImageOps
    import arabic_reshaper
    from bidi.algorithm import get_display

    from PIL import features
    RAQM = features.check("raqm")  # يشكّل العربية ويسمح بالخطوط العريضة الحديثة
    W_, H_ = (1080, 1920) if vertical else (1280, 720)
    YELLOW, WHITE, BLACK = (255, 212, 0), (255, 255, 255), (0, 0, 0)

    title = title.replace("!", "").strip()  # خط الكوفي لا يحوي علامة التعجب ولا الأرقام اللاتينية
    latin = bool(re.search(r"[A-Za-z0-9%.,:]", title))

    def shape(s):
        return s if RAQM else get_display(arabic_reshaper.reshape(s))

    def get_font(size):
        engine = ImageFont.Layout.RAQM if RAQM else ImageFont.Layout.BASIC
        name = "Noto Kufi Arabic:bold" if RAQM and not latin else "Noto Naskh Arabic:bold"
        try:
            fp = subprocess.run(["fc-match", name, "-f", "%{file}"],
                                capture_output=True, text=True).stdout.strip()
            return ImageFont.truetype(fp, size, layout_engine=engine)
        except Exception:
            return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                                      int(size * 0.8), layout_engine=engine)

    img = None
    if art_prompt:
        try:
            art = ai_art(art_prompt, vertical=vertical)
            if art is not None:
                img = ImageOps.fit(art, (W_, H_))
        except Exception as e:
            print("art error:", e)
    queries = [photo_query] if isinstance(photo_query, str) else list(photo_query or [])
    for query in [x for x in queries if x]:
        if img is not None:
            break
        for attempt in dict.fromkeys([query, query.split()[-1]]):
            try:
                photo = pixabay_photo(attempt, vertical=vertical, subject=subject or title)
                if photo is not None:
                    img = ImageEnhance.Contrast(ImageOps.fit(photo, (W_, H_))).enhance(1.15)
                    img = ImageEnhance.Color(img).enhance(1.25)
                    break
            except Exception as e:
                print("photo error:", e)
    if img is None:
        if not allow_video_frame_fallback:
            raise RuntimeError("no suitable thumbnail image found; video-frame fallback is disabled")
        source_video = pathlib.Path(video_path) if video_path else LONG / "full.mp4"
        if not source_video.is_file():
            raise RuntimeError("no suitable thumbnail image found and no rendered video is available")
        total = dur(source_video)
        best, best_score = None, -1
        for k in range(8):
            fr = W / f"fr{k}.jpg"
            try:
                sh(["ffmpeg", "-y", "-ss", f"{total * (k + 0.5) / 8:.2f}", "-i", str(source_video),
                    "-frames:v", "1", str(fr)])
                im = Image.open(fr).convert("RGB").resize((320, 180))
                sat = ImageStat.Stat(im.convert("HSV")).mean[1]
                con = ImageStat.Stat(im.convert("L")).stddev[0]
                if sat + con > best_score:
                    best, best_score = fr, sat + con
            except Exception:
                pass
        if best is None:
            sh(["ffmpeg", "-y", "-ss", "2", "-i", str(source_video), "-frames:v", "1", str(W / "frame.jpg")])
            best = W / "frame.jpg"
        img = ImageOps.fit(Image.open(best).convert("RGB"), (W_, H_))
        img = ImageEnhance.Color(img).enhance(1.5)
        img = ImageEnhance.Contrast(img).enhance(1.2)

    # لا نقص الجملة من وسطها (كان يظهر "هل يؤثر القمر على")، ولا ننتهي بحرف معلّق
    words = title.split()[:6]
    while words and words[-1] in ("على", "في", "من", "إلى", "الى", "عن", "مع", "أن", "ان", "لا", "هل", "و", "أو"):
        words.pop()
    if words:
        # تعتيم علوي خفيف خلف النص فقط، وبقية الصورة تبقى زاهية
        ov = Image.new("RGBA", (W_, H_), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        fade = int(H_ * (0.55 if vertical else 0.6))
        for y in range(fade):
            od.line([(0, y), (W_, y)], fill=(0, 0, 0, int(175 * (1 - (y / fade) ** 2))))
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")

        dr = ImageDraw.Draw(img)
        rtl = {"direction": "rtl", "language": "ar"} if RAQM else {}
        room = W_ - 120

        def width(t, font):
            return dr.textlength(shape(t), font=font, **rtl)

        def wrap(font):
            lines = [words[0]]
            for w_ in words[1:]:
                if width(lines[-1] + " " + w_, font) <= room:
                    lines[-1] += " " + w_
                else:
                    lines.append(w_)
            return lines

        # أكبر خط يجعل النص في سطر واحد، وإلا سطرين
        sizes = range(190 if vertical else 200, 79, -8)
        fs = next((n for n in sizes if n >= 140 and len(wrap(get_font(n))) == 1), None)
        # في الصورة الأفقية نصغّر السطرين حتى يبقى نصف الصورة السفلي ظاهرًا
        fs = fs or next((n for n in sizes if (vertical or n <= 136) and len(wrap(get_font(n))) <= 2
                         and all(width(w_, get_font(n)) <= room for w_ in words)), 80)
        font = get_font(fs)
        lines = wrap(font)
        lh = int(fs * 1.4)
        y0 = 360 if vertical else 20
        bold, edge = max(2, fs // 50), max(8, fs // 13)
        for i, ln in enumerate(lines):
            parts = ln.split()
            if i == len(lines) - 1:  # الكلمة الأخيرة بالأصفر
                pieces = [(" ".join(parts[:-1]), WHITE), (parts[-1], YELLOW)]
            else:
                pieces = [(ln, WHITE)]
            x = (W_ + width(ln, font)) / 2
            # من اليمين إلى اليسار: أول السطر يُرسم أولًا وتنتهي الكلمة الأخيرة في اليسار
            for part, col in pieces:
                if not part:
                    continue
                t = shape(part)
                wd = width(part, font)
                pos = (x - wd, y0 + i * lh)
                dr.text(pos, t, font=font, fill=BLACK, stroke_width=edge + bold, stroke_fill=BLACK, **rtl)
                dr.text(pos, t, font=font, fill=col, stroke_width=bold, stroke_fill=col, **rtl)
                x -= wd + width(" ", font)

    for quality in (92, 85, 75, 65, 55, 45, 35):
        img.save(out, "JPEG", quality=quality, optimize=True)
        if os.path.getsize(out) < 2_000_000:
            break
    if os.path.getsize(out) >= 2_000_000:
        raise RuntimeError("thumbnail remains over the 2 MB upload limit after compression")
    return out


def clean(s):
    return str(s).replace("<", "").replace(">", "")


def trim_tags(tags):
    out, size = [], 0
    for t in map(clean, tags):
        size += len(t) + 3
        if size > 480:
            break
        out.append(t)
    return out


def cut_bytes(s, n):
    return clean(s).encode()[:n].decode("utf-8", "ignore")


def localized(t_ar, d_ar, t_en, d_en):
    """عنوان ووصف بالعربية والإنجليزية. يعيد None إن لم تتوفر الإنجليزية."""
    if not (t_en and d_en):
        return None
    return {
        "ar": {"title": clean(t_ar)[:100], "description": cut_bytes(d_ar, 5000)},
        "en": {"title": clean(t_en)[:100], "description": cut_bytes(d_en, 5000)},
    }


def add_langs(loc, t_ar, d_ar, src, tails, suffix=""):
    """يضيف الإسبانية والبرتغالية إلى الترجمات، ويتجاوز اللغة الناقصة."""
    for code, tail in tails.items():
        t, ds = src.get("title_" + code), src.get("description_" + code)
        if t and ds:
            loc = loc or {"ar": {"title": clean(t_ar)[:100], "description": cut_bytes(d_ar, 5000)}}
            if suffix:
                t = t.replace(suffix.strip(), "").strip()
            loc[code] = {"title": clean(t[:100 - len(suffix)] + suffix),
                         "description": cut_bytes(ds + tail, 5000)}
    return loc


PUBLISH_UTC = (14, 53)  # موعد النشر الحالي: 17:53 بتوقيت اليمن


def publish_status():
    """يحدد موعداً آمناً بعد رفع الملفين، مع إبقائهما خاصين حتى ينجح جدولهما معاً."""
    privacy = os.environ.get("PRIVACY") or "public"
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if privacy == "public":
        now = datetime.now(timezone.utc)
        at = now.replace(hour=PUBLISH_UTC[0], minute=PUBLISH_UTC[1], second=0, microsecond=0)
        # YouTube scheduled publishing needs a future time; if today's slot is too close/past, use tomorrow.
        if at - now <= timedelta(minutes=30):
            at += timedelta(days=1)
        status.update(privacyStatus="private", publishAt=at.strftime("%Y-%m-%dT%H:%M:%SZ"))
        print("pair scheduled for", status["publishAt"])
    return status


def upload(yt, path, title, description, tags, loc=None):
    def send(with_loc):
        body = {
            "snippet": {
                "title": clean(title)[:100],
                "description": cut_bytes(description, 5000),
                "tags": trim_tags(tags),
                "categoryId": "27",
                "defaultLanguage": "ar",
                "defaultAudioLanguage": "ar",
            },
            # Upload both assets as private first. They are scheduled only after BOTH uploads succeed.
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        }
        part = "snippet,status"
        if with_loc:
            body["localizations"] = loc
            part += ",localizations"
        req = yt.videos().insert(part=part, body=body,
                                 media_body=MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True))
        resp = None
        while resp is None:
            _, resp = req.next_chunk(num_retries=5)
        return resp

    if loc:
        try:
            return send(True)
        except HttpError as e:
            print("localizations rejected, uploading without them:", str(e)[:200])
    return send(False)


yt = None
yt_edit = None
if not DRY_RUN:
    creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                        client_id=os.environ["YTCLIENTID"],
                        client_secret=os.environ["YTCLIENTSECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    yt = build("youtube", "v3", credentials=creds)

    # videos.update requires an edit-capable OAuth scope; use the dedicated edit refresh token.
    edit_refresh = os.environ.get("YTREFRESH_EDIT")
    if edit_refresh:
        edit_creds = Credentials(
            None, refresh_token=edit_refresh,
            client_id=os.environ.get("YTCLIENTID_EDIT") or os.environ["YTCLIENTID"],
            client_secret=os.environ.get("YTCLIENTSECRET_EDIT") or os.environ["YTCLIENTSECRET"],
            token_uri="https://oauth2.googleapis.com/token")
        yt_edit = build("youtube", "v3", credentials=edit_creds)
    else:
        yt_edit = yt

# نهاية الفيديو الطويل: دعوة للاشتراك بصوت المعلّق نفسه (لا تضاف للـShort حتى يبقى حلقة متصلة)
outro = {"narration": "اشْتَرِكُوا فِي الْقَنَاةِ، وَفَعِّلُوا الْجَرَسَ، لِيَصِلَكُمْ كُلُّ جَدِيدٍ.",
         "visual_query_en": d.get("subject_en") or d.get("thumb_query_en") or d["scenes"][-1]["visual_query_en"],
         "outro": True}
long_path = None
starts, total = [], 0.0
desc, desc_en = "", None


def queue_thumb(vid, path):
    """يحفظ الصورة ليرفعها workflow الصور لاحقًا."""
    pathlib.Path("thumbs_approved").mkdir(exist_ok=True)
    shutil.copy(path, f"thumbs_approved/{vid}.jpg")
    pending = pathlib.Path("thumbs_pending.txt")
    ids = pending.read_text().split() if pending.exists() else []
    # الأحدث أولًا: المشاهدات تأتي في الساعات الأولى
    pending.write_text("".join(v + "\n" for v in [vid] + [i for i in ids if i != vid]))
    print("thumbnail queued for", vid)


def thumbnail():
    queries = [d.get("thumb_query_en")] + [sc["visual_query_en"] for sc in d["scenes"][:3]]
    return make_thumb(d.get("thumb_text") or d["title"],
                      art_prompt=d.get("thumb_art_prompt"), accent=d.get("thumb_accent"),
                      photo_query=queries, subject=d["topic"])


def short_thumbnail(sd):
    queries = [sd.get("thumb_query_en") or d.get("thumb_query_en")] + [
        sc["visual_query_en"] for sc in sd["scenes"][:3]
    ]
    return make_thumb(
        sd.get("thumb_text") or sd.get("hook_text") or d.get("thumb_text") or d["title"],
        out="thumb_short.jpg", accent=sd.get("thumb_accent") or d.get("thumb_accent"),
        photo_query=queries, vertical=True, subject=d["topic"],
        video_path=W / "short" / "full.mp4",
    )


SHORT_MAX_SECONDS = 65.0


def short_video(sd):
    path = build_video(sd["scenes"], "short", 1080, 1920, SHORT_STYLE, 3,
                       cut=2.8, hook=sd.get("hook_text"))[0]
    seconds = validate_media_file(path, expected_width=1080, expected_height=1920)
    if seconds > SHORT_MAX_SECONDS:
        raise ValueError(
            f"Short duration {seconds:.1f}s exceeds the {SHORT_MAX_SECONDS:.0f}s channel quality limit"
        )
    print(f"Short preflight passed: {seconds:.1f}s, 1080x1920, {pathlib.Path(path).stat().st_size / (1024 * 1024):.2f} MiB")
    return path


sd = d.get("short")
if not sd or not sd.get("scenes"):
    raise RuntimeError("Daily Short missing; no video will be uploaded")
validate_short_payload(sd)
# Build and validate BOTH outputs before the first YouTube upload.
short_path = short_video(sd)
long_path, starts, total = build_video(d["scenes"] + [outro], "long", 1280, 720, LONG_STYLE, 5, cut=4.0)
long_seconds = validate_long_file(long_path)
print(f"Long video preflight passed: {long_seconds:.1f}s, 1280x720, {pathlib.Path(long_path).stat().st_size / (1024 * 1024):.2f} MiB")
desc = (d["description"] + chapters(d["scenes"], starts, total) + "\n\n"
        + "\n".join(d.get("sources", [])) + "\n\nمقاطع الفيديو: " + CREDITS)
desc_en = None
if d.get("description_en"):
    desc_en = (d["description_en"] + "\n\n" + "\n".join(d.get("sources", []))
               + "\n\nVideo clips: " + CREDITS)

if DRY_RUN:
    pathlib.Path("metadata.json").write_text(
        json.dumps({**d, "final_description": desc}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("thumbnail:", thumbnail())
    print("short thumbnail:", short_thumbnail(sd))
    print("short:", short_path)
    print("DRY RUN: nothing was uploaded")
    raise SystemExit(0)

sources = "\n".join(d.get("sources", []))
long_loc = add_langs(localized(d["title"], desc, d.get("title_en"), desc_en), d["title"], desc, d,
                     {"es": "\n\n" + sources + "\n\nVideos: " + CREDITS,
                      "pt": "\n\n" + sources + "\n\nVídeos: " + CREDITS})
resp = upload(yt, long_path, d["title"], desc, d.get("tags", [])[:15],
              loc=long_loc)
print("long video uploaded privately:", resp["id"])
cover = None
try:
    cover = thumbnail()
    yt_edit.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(cover)).execute()
    print("thumbnail OK")
except Exception as e:
    print("thumbnail failed:", e)
    if cover:
        queue_thumb(resp["id"], cover)

if short_path:
    try:
        s_title = (sd.get("title") or d["title"]).replace("#Shorts", "").strip()[:88] + " #Shorts"
        s_desc = ((sd.get("description") or d["description"]) + "\n\nالفيديو الكامل: https://youtu.be/"
                  + resp["id"] + "\n\n#Shorts\n\nمقاطع الفيديو: " + CREDITS)
        s_tags = d.get("tags", [])[:10] + ["Shorts"]
        s_loc = None
        if sd.get("title_en") and sd.get("description_en"):
            s_loc = localized(s_title, s_desc, sd["title_en"].replace("#Shorts", "").strip()[:88] + " #Shorts",
                              sd["description_en"] + "\n\nFull video: https://youtu.be/" + resp["id"]
                              + "\n\n#Shorts\n\nVideo clips: " + CREDITS)
        link = ": https://youtu.be/" + resp["id"] + "\n\n#Shorts\n\n"
        s_loc = add_langs(s_loc, s_title, s_desc, sd,
                          {"es": "\n\nVideo completo" + link + "Videos: " + CREDITS,
                           "pt": "\n\nVídeo completo" + link + "Vídeos: " + CREDITS}, " #Shorts")
        sr = upload(yt, short_path, s_title, s_desc, s_tags, loc=s_loc)
        print("short video uploaded privately:", sr["id"])

        def update_video_status(video_id, status):
            return yt_edit.videos().update(
                part="status", body={"id": video_id, "status": status}
            ).execute()

        # Publish as a pair. If either status update fails, publish_pair attempts to keep both private.
        target_status = publish_status()
        publish_pair(update_video_status, resp["id"], sr["id"], target_status)
        hist.append(d["topic"])
        json.dump(hist, open("topics.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("both videos released/scheduled successfully")
        cover = None
        try:  # يوتيوب يقبل صورة الـShort بعد اكتمال معالجته
            cover = short_thumbnail(sd)
            time.sleep(180)
            yt_edit.thumbnails().set(videoId=sr["id"], media_body=MediaFileUpload(cover)).execute()
            print("short thumbnail OK")
        except Exception as e:
            print("short thumbnail failed:", e)
            if cover:
                queue_thumb(sr["id"], cover)
    except Exception as e:
        print("short upload or pair scheduling failed; verify both video privacy states in YouTube Studio before retrying:", e)
        raise
else:
    raise RuntimeError("Daily Short was not built; nothing was uploaded")
