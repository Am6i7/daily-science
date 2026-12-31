import atexit
import shutil
from media_quality import audit_script, audit_media, audit_thumbnail, ensure_hashtags, write_quality_report, QualityGateError
from source_verification import verify_source_urls, format_source_records, repair_sources
from production_schedule import youtube_status, publication_time
from gemini_router import GeminiRouter
from datetime import datetime, timedelta, timezone
import os, json, random, subprocess, asyncio, pathlib, requests, re, time, wave, difflib, math, array
from google import genai
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

VOICE = os.environ.get("EDGEVOICE") or "ar-SA-HamedNeural"  # فصحى بلكنة سعودية عند تعذر Gemini TTS
GVOICE = os.environ.get("GEMINIVOICE") or "Charon"
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
W = pathlib.Path("work")
W.mkdir(exist_ok=True)
LONG = W / "long"

# أحجام الترجمة بالبكسل: (حجم الخط، سُمك الحد، البعد عن الأسفل)
LONG_STYLE = (64, 5, 80)
SHORT_STYLE = (112, 9, 460)
FPS = 30
CREDITS = "Pixabay, NASA" + (", Pexels" if os.environ.get("PEXELSKEY") else "")
DRY_RUN = os.environ.get("DRY_RUN") == "true"  # يصنع الفيديو ولا ينشره

# النمط يُختار برمجيًا بالتتابع، ثم يُفرض على كل استجابة وإصلاح.
STYLE_PROFILES = {
    "what_if": "ماذا لو؟: ابنِ فرضية علمية محددة، ثم تتبّع سلسلة نتائج سببية مترابطة من الأثر الأول إلى النتيجة الأوسع، مع الفصل بين الثابت والنموذج والافتراض.",
    "unusual_creature": "أسرار الكائنات الغريبة: اكشف تكيفًا أو قدرة غير مألوفة لكائن محدد، واربط كل مشهد بتفسير علمي واضح.",
    "myth_busting": "تصحيح المفاهيم الشائعة: اذكر اعتقادًا شائعًا بصياغة منصفة، ثم اختبره بالأدلة وبيّن الجزء الصحيح والخاطئ.",
    "everyday_technology": "كيف تعمل التقنيات اليومية؟: فكّك تقنية مألوفة إلى خطوات مترابطة من المدخلات إلى الآلية فالنتيجة، بلغة بسيطة.",
    "top_list": "أربعة كائنات مدهشة: قائمة تنازلية من أربعة كائنات حقيقية تجمعها صفة واحدة (الأغرب، الأبرع تمويهًا، الأشد سمية...)، وأقواها في الآخر.",
}
STYLE_NAMES = {
    "what_if": "ماذا لو؟",
    "unusual_creature": "أسرار الكائنات الغريبة",
    "myth_busting": "تصحيح المفاهيم الشائعة",
    "everyday_technology": "كيف تعمل التقنيات اليومية",
    "top_list": "أربعة كائنات مدهشة",
}
hist = json.load(open("topics.json", encoding="utf-8")) if os.path.exists("topics.json") else []
EXPECTED_FORMAT = list(STYLE_PROFILES)[len(hist) % len(STYLE_PROFILES)]


def build_prompt(fmt):
    return (open("prompt.txt", encoding="utf-8").read()
            .replace("HISTORY", " | ".join(hist[-80:]))
            .replace("NARRATIVE_STYLE", STYLE_PROFILES[fmt])
            .replace("REQUIRED_FORMAT", fmt)
            .replace("STYLE_NAME", STYLE_NAMES[fmt]))


PROMPT = build_prompt(EXPECTED_FORMAT)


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
        groups[kind].append((int(v.get("statistics", {}).get("viewCount", 0)), title.replace("#Shorts", "").strip()))
    lines = []
    for kind, rows in groups.items():
        if len(rows) < 4:  # عينة أصغر من هذا لا تدل على شيء
            continue
        rows.sort(reverse=True)
        k = min(3, len(rows) // 2)
        lines.append(f"{kind} الأكثر مشاهدة: " + " | ".join(f"{t} ({n})" for n, t in rows[:k]))
        lines.append(f"{kind} الأقل مشاهدة: " + " | ".join(f"{t} ({n})" for n, t in rows[-k:]))
    if not lines:
        print("channel stats: not enough videos yet")
        return ""
    print("channel stats used:", len(videos), "videos")
    return ("\n\n## أداء القناة (العناوين وعدد المشاهدات)\n" + "\n".join(lines)
            + "\nاستفد من نوع المواضيع وأسلوب العناوين الأكثر مشاهدة في اختيارك، دون تكرار أي موضوع سابق، "
              "ودون مبالغة أو تضحية بالدقة العلمية. العينة صغيرة، فاعتبرها إشارة لا قاعدة.")


LESSONS = channel_lessons()
PROMPT += LESSONS
SHORT_FOR = os.environ.get("SHORT_FOR", "").strip()  # معرف فيديو طويل منشور ينقصه Short
if SHORT_FOR and hist:
    PROMPT += f'\n\nاستثناء من قاعدة التكرار: اكتب هذه المرة عن هذا الموضوع تحديدًا: "{hist[-1]}".'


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
router = GeminiRouter(client, preferred_model=os.environ.get("GEMINIMODEL"))
atexit.register(router.write_report)

def candidate_models():
    """Only return the four reviewed models from gemini_router.py."""
    return list(router.models)


def check(x):
    """يرفض الرد الناقص قبل أن يتعطل البرنامج في منتصف الفيديو."""
    for k in ("title", "description", "topic", "scenes"):
        if not x.get(k):
            raise ValueError(f"missing field: {k}")
    if x.get("format") != EXPECTED_FORMAT:
        raise ValueError(f"format must match this run's required pattern: {EXPECTED_FORMAT}")
    for sc in x["scenes"]:
        if not sc.get("narration", "").strip() or not sc.get("visual_query_en"):
            raise ValueError("incomplete scene")
    return x

def duplicate_of(x, model):
    """يعيد الموضوع السابق إن كانت الفكرة العلمية نفسها مكررة، وإلا None."""
    if not hist:
        return None
    if x["topic"].strip() in hist:
        return x["topic"].strip()
    q = (
        "هل الفكرة العلمية الأساسية للموضوع الجديد هي نفسها فكرة أحد المواضيع السابقة ولو اختلفت الصياغة؟ "
        "اشتراك المجال وحده (مثل: الفضاء) ليس تكرارًا. "
        'أخرج JSON فقط: {"duplicate": "نص الموضوع السابق المطابق، أو فارغ"}\n'
        f'الموضوع الجديد: {x["topic"]} — {x["title"]}\nالمواضيع السابقة: '
        + " | ".join(hist[-80:])
    )
    try:
        response, used_model = router.generate_content(
            q, preferred_model=model, config={"response_mime_type": "application/json"}
        )
        print("duplicate check used", used_model)
        return str(json.loads(response.text).get("duplicate") or "").strip() or None
    except Exception as exc:
        print("duplicate check skipped:", str(exc)[:150])
        return None


cands = candidate_models()
print("models to try:", cands)


def ask_json(contents, first, parse, label, rounds=2):
    """Delegate every text/JSON request to the bounded approved-model router."""
    for rnd in range(rounds):
        try:
            response, used_model = router.generate_content(
                contents,
                preferred_model=first,
                config={"response_mime_type": "application/json"},
            )
            return parse(json.loads(response.text)), used_model
        except Exception as exc:
            print(label, "router cycle", rnd + 1, "failed:", str(exc)[:250])
            if rnd < rounds - 1:
                time.sleep(45 * (rnd + 1))
    return None, None


OPEN_SOURCES = ("فضّل الصفحات التي تسمح بالفتح الآلي: nasa.gov و noaa.gov و usgs.gov و nih.gov "
                "و esa.int. وتجنّب si.edu (ومنه ocean.si.edu) و nature.com و science.org و sciencedirect.com و pnas.org و britannica.com "
                "لأنها كثيرًا ما تحجب الفحص الآلي.")


def write_script(avoid_source_urls=None):
    """سيناريو جديد غير مكرر، مع استبعاد روابط المصادر التي حجبها الناشر."""
    prompt = PROMPT + "\n\n" + OPEN_SOURCES
    if avoid_source_urls:
        blocked = "\n".join(f"- {url}" for url in sorted(set(avoid_source_urls)))
        prompt += (
            "\n\n## روابط مصادر غير قابلة للتحقق في المحاولات السابقة\n"
            "لا تستخدم الروابط التالية، ولا تعاود استخدام الصفحة نفسها مع معاملات تتبع مختلفة. "
            "استبدلها بصفحات مباشرة مفتوحة الوصول من ناشرين علميين موثوقين، "
            "وتأكد من أن كل مصدر يدعم الادعاء المحدد. لا تضع الصفحة الرئيسية بدل المقال العلمي:\n"
            + blocked
        )
    for attempt in range(3):
        x, name = ask_json(prompt, cands[0], check, "script", rounds=4)
        if x is None:
            raise RuntimeError("Gemini failed on all models")
        old = duplicate_of(x, name) if attempt < 2 and not SHORT_FOR else None  # لا نضيّع فيديو اليوم
        if not old:
            print("OK with", name)
            return x, name
        print("duplicate topic:", x["topic"], "~", old)
        prompt += f'\n\nمرفوض لأنه مكرر: "{x["topic"]}". اختر فكرة مختلفة تمامًا من مجال آخر.'


REVIEW = f"""أنت مدقق علمي ومحرر صارم. راجع سيناريو الفيديو التالي (JSON):
1. صحح أي معلومة خاطئة، واحذف أي رقم أو ادعاء غير متأكد منه.
2. احذف المبالغات مثل: أكبر، أول، الوحيد، دائمًا، إلا إن كانت ثابتة علميًا. وتأكد أن visual_query_en يطابق ما يقال في مشهده.
3. اجعل أول جملة منطوقة في الـShort سؤالًا مثيرًا أو حقيقة غير متوقعة من 4 إلى 6 كلمات فقط، بلا تحية أو مقدمة. أبقِ سرد الـShort من 55 إلى 70 كلمة ليناسب 25–35 ثانية، واختم بسؤال ذكي واضح يدعو للتعليق.
4. احذف الحشو والتكرار، مع الحفاظ على عدد المشاهد وطول السرد تقريبًا.
5. أبقِ السرد مشكلًا تشكيلًا كاملًا، وأبقِ كل الحقول.
6. تأكد أن title_en و title_es و title_pt (في الفيديو والـShort) تطابق معنى title العربي تمامًا، وصححها إن اختلفت أو إن غيّرت العنوان العربي.
7. لا تغيّر قيمة format المطلوبة في هذه الجولة؛ القيمة الإلزامية هي: {EXPECTED_FORMAT}.
8. يجب أن تكون sources من 2 إلى 4 كائنات، ولكل مصدر title وURL مباشر وsupports يحدد الادعاء الذي يدعمه. لا تخترع مصدرًا أو رابطًا.
9. إذا كان format هو what_if، فتحقق من وجود what_if_chain بأربع مراحل سببية مرتبة ومطابقة للمشاهد. لا تجعل الفرضية حقيقة مؤكدة ولا تعرض نتيجة تخمينية كأنها يقين.
10. إذا كان في المشاهد حقل subject_en لكل مشهد (نمط القائمة) فأبقه، وتأكد أنه اسم الكائن الذي يتحدث عنه المشهد.
أخرج JSON فقط بالشكل نفسه.

"""


def review(draft, model, avoid_source_urls=None):
    """مراجعة ثانية. عند أي خلل نبقي المسودة الأصلية."""
    def words(scenes):
        return sum(len(x["narration"].split()) for x in scenes)

    def parse(data):
        new = check(data)
        if words(new["scenes"]) < 0.75 * words(draft["scenes"]):
            raise ValueError("review shortened the script too much")
        old_short, new_short = draft.get("short") or {}, new.get("short") or {}
        if old_short.get("scenes"):
            sc = new_short.get("scenes") or []
            if not sc or not all(x.get("narration") and x.get("visual_query_en") for x in sc):
                raise ValueError("review broke the short")
        return {**draft, **new, "short": {**old_short, **new_short}}

    review_prompt = REVIEW
    if avoid_source_urls:
        blocked = "\n".join(f"- {url}" for url in sorted(set(avoid_source_urls)))
        review_prompt += (
            "\n11. لا تعاود استخدام أي رابط مصدر سبق أن حُجب أو تعذّر التحقق منه. "
            "استبدله بصفحة علمية مباشرة مفتوحة الوصول تدعم الادعاء نفسه:\n"
            + blocked
        )
    new, name = ask_json(review_prompt + json.dumps(draft, ensure_ascii=False), model, parse, "review", rounds=3)
    if new is None:
        print("review skipped: all models failed")
        return draft
    print("review OK with", name)
    return new


def repair(draft, model, avoid_source_urls=None):
    """يطلب من النموذج إصلاح ما خالف الشروط (غالبًا سرد أقصر من المطلوب) قبل صنع الفيديو."""
    def distance(x):  # الأقل أفضل
        a = audit_script(x, expected_format=EXPECTED_FORMAT)
        n = a["metrics"]["longWordCount"]
        sn = a["metrics"]["shortWordCount"]
        return (len(a["errors"]), len(a["fixable"]), max(240 - n, n - 300, 0), max(55 - sn, sn - 70, 0))

    best = draft
    for attempt in range(3):
        a = audit_script(best, expected_format=EXPECTED_FORMAT)
        problems = a["errors"] + a["fixable"]
        if not problems:
            break
        print("script repair", attempt + 1, "|", " | ".join(problems)[:300])
        ask = ("أصلح سيناريو الفيديو التالي (JSON) ليحقق الشروط. المشاكل الحالية:\n- "
               + "\n- ".join(problems)
               + "\nالشروط: الفيديو الطويل من 8 إلى 10 مشاهد ومجموع سرده من 255 إلى 285 كلمة (نحو 30 كلمة لكل مشهد)، "
                 "والـShort أربعة مشاهد من 55 إلى 70 كلمة، وأول جملة منطوقة فيه 4–6 كلمات، وآخر جملة سؤال يدعو للتعليق. نص صورة كل فيديو من كلمتين إلى 3 كلمات ولا يكرر العنوان. إن كان السرد قصيرًا فأضف شرحًا ومعلومات ثابتة علميًا، "
                 "لا حشوًا ولا تكرارًا. أبقِ التشكيل الكامل وكل الحقول. أخرج JSON فقط بالشكل نفسه.\n\n"
               + json.dumps(best, ensure_ascii=False))
        if avoid_source_urls:
            blocked = "\n".join(f"- {url}" for url in sorted(set(avoid_source_urls)))
            ask += (
                "\nلا تستخدم روابط المصادر التالية مجددًا؛ استبدلها بروابط مباشرة مفتوحة الوصول "
                "من ناشرين علميين موثوقين تدعم الادعاءات نفسها:\n"
                + blocked
            )
        new, _ = ask_json(ask, model, check, "script repair", rounds=2)
        if new is None:
            break
        new = {**best, **new, "short": {**(best.get("short") or {}), **(new.get("short") or {})}}
        if distance(new) < distance(best):
            best = new
    return best


def safe_fixes(x):
    """إصلاحات مضمونة للعيوب الشكلية إن لم يصلحها النموذج."""
    short = x.get("short") or {}
    for owner, fallback in ((x, "السر الخفي"), (short, "شاهد السر")):
        if owner and not 2 <= len(str(owner.get("thumb_text") or "").split()) <= 3:
            owner["thumb_text"] = fallback
    scenes = short.get("scenes") or []
    if scenes:
        last = str(scenes[-1].get("narration") or "").rstrip()
        if not re.search(r"[؟?][\s\"'»)]*$", last):
            scenes[-1]["narration"] = last.rstrip(" .!؛،") + ". فَمَا رَأْيُكَ أَنْتَ؟"
    return x


def grow_short(x, model):
    short = x.get("short") or {}
    scenes = short.get("scenes") or []
    if len(scenes) != 4 or 55 <= sum(len(str(c.get("narration", "")).split()) for c in scenes) <= 70:
        return x

    def parse(data):
        lines = [str(t).strip() for t in data["lines"]]
        if len(lines) != 4 or not 55 <= sum(len(t.split()) for t in lines) <= 70:
            raise ValueError(f"short lines have {sum(len(t.split()) for t in lines)} words")
        return lines

    ask = ("هذه أربعة مقاطع من سرد فيديو قصير. أعد كتابتها ليكون كل مقطع من 15 إلى 16 كلمة (المجموع 60 إلى 66 كلمة) "
           "بمعلومات علمية ثابتة دون حشو أو تكرار، مع تشكيل كامل. أول جملة 4 إلى 6 كلمات، وآخر جملة سؤال للجمهور. "
           'أخرج JSON فقط: {"lines": ["...", "...", "...", "..."]}\n' + json.dumps(
               [c.get("narration") for c in scenes], ensure_ascii=False))
    lines, _ = ask_json(ask, model, parse, "grow short", rounds=2)
    if lines:
        for scene, line in zip(scenes, lines):
            scene["narration"] = line
    return x


def new_sources(x, model):
    """يعيد دالة تطلب من النموذج مراجع بديلة للسيناريو نفسه."""
    def ask(kept, blocked):
        text = " ".join(str(s.get("narration", "")) for s in x.get("scenes", []))
        q = ("اقترح 4 مراجع علمية تدعم ادعاءات هذا السرد. " + OPEN_SOURCES
             + " لكل مرجع: title و url (رابط HTTPS مباشر لصفحة تعرف يقينًا أنها موجودة) و supports "
               "(جملة عربية من 6 كلمات على الأقل تحدد الادعاء المدعوم فعلًا في الصفحة). "
             + "\nروابط فشلت فلا تكررها:\n" + "\n".join(blocked)
             + "\nمراجع مقبولة (اقترح من نطاق مختلف عنها):\n" + "\n".join(s["url"] for s in kept)
             + '\nأخرج JSON فقط: {"sources": [{"title": "", "url": "", "supports": ""}]}\nالسرد: ' + text)
        found, _ = ask_json(q, model, lambda data: list(data["sources"]), "new sources", rounds=2)
        return found
    return ask


unavailable_source_urls = set()
for draft_no in range(3):
    # نمط القائمة أصعب من غيره: إن رُفض مرتين نرجع لنمط عادي حتى لا يضيع فيديو اليوم
    if draft_no == 2 and EXPECTED_FORMAT == "top_list":
        EXPECTED_FORMAT = "unusual_creature"
        PROMPT = build_prompt(EXPECTED_FORMAT) + LESSONS
        REVIEW = REVIEW.replace("top_list", EXPECTED_FORMAT, 1)
        print("top_list rejected twice, falling back to", EXPECTED_FORMAT)
    draft, m = write_script(unavailable_source_urls)
    d = safe_fixes(grow_short(
        repair(review(draft, m, unavailable_source_urls), m, unavailable_source_urls),
        m,
    ))
    result = audit_script(d, expected_format=EXPECTED_FORMAT)

    # لا نسمح للمراجعة أو الإصلاح بإعادة إدراج رابط سبق أن حُجب.
    reused_blocked_urls = sorted(
        {
            str(source.get("url") or "").strip()
            for source in (d.get("sources") or [])
            if isinstance(source, dict)
        }
        & unavailable_source_urls
    )
    if reused_blocked_urls:
        result["errors"].append(
            "أُعيد استخدام رابط مصدر سبق أن تعذّر التحقق منه: "
            + ", ".join(reused_blocked_urls)
        )
        result["passed"] = False

    # لا نتحقق من الشبكة إلا بعد اجتياز البنية والمحتوى كل الشروط المحلية.
    if result["passed"]:
        source_errors, checked_sources = verify_source_urls(d.get("sources"))
        if source_errors:
            unavailable_source_urls.update(
                str(c["url"]) for c in checked_sources if c.get("verified") is False and c.get("url")
            )
            print("replacing unreachable sources:", "; ".join(source_errors)[:400])
            fixed = repair_sources(d.get("sources"), new_sources(d, m), unavailable_source_urls)
            if fixed:
                d["sources"], checked_sources = fixed
                source_errors = []
        result["sourceVerification"] = checked_sources
        if source_errors:
            result["errors"].extend(source_errors)
            result["passed"] = False

    if result["passed"]:
        break
    problems = result.get("errors", []) + result.get("fixable", [])
    print("draft", draft_no + 1, "rejected:", "; ".join(problems)[:700])

quality_results = [result]
write_quality_report(quality_results)
if not result["passed"]:
    problems = result.get("errors", []) + result.get("fixable", [])
    raise QualityGateError("Strict script/source quality gate failed: " + "; ".join(problems))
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
    """Gemini vision ranks stock clips through the same bounded router as JSON calls."""
    if not groups:
        return []
    if len(checks_failed) >= 5:
        return None
    try:
        from google.genai import types
        what = (
            "Each clip is shown as several frames taken from the exact seconds and crop the viewer will see. "
            "Keep a clip only if the right thing is clearly visible in every frame, not cut off by the crop."
            if final else "Each clip is shown as one preview frame."
        )
        parts = [
            f"You pick stock footage for a science video. Main subject of the whole video: {subject}. "
            f"The narrator says in this scene (Arabic): {say}\nIntended shot: {q}\n{what}\n"
            "A clip fits only if a viewer would agree: it clearly shows the main subject, or it shows exactly "
            "the thing this sentence talks about. Never keep a different animal or a different object in "
            "place of the main subject. Reject blurry or very dark clips, text, logos and green screen. "
            'Reply with JSON only: {"keep": [clip numbers, best first]} (empty list if none fits).'
        ]
        for i, pics in enumerate(groups):
            parts.append(f"Clip {i}:")
            parts.extend(types.Part.from_bytes(data=pic, mime_type="image/jpeg") for pic in pics)
        response, used_model = router.generate_content(
            parts, preferred_model=m, config={"response_mime_type": "application/json"}
        )
        keep = [int(k) for k in json.loads(response.text)["keep"]]
        print("clip check used", used_model)
        return [i for i in dict.fromkeys(keep) if 0 <= i < len(groups)]
    except Exception as exc:
        print("clip check skipped:", str(exc)[:180])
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
    for at in dict.fromkeys([start, 0.0]):  # اللقطة أقصر مما تقول بياناتها: نقص من أولها
        sh(["ffmpeg", "-y", "-ss", f"{at:.2f}", "-i", str(raw), "-t", "6", "-an",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", str(seg)])
        if seg.stat().st_size > 5000:
            return seg
    raise RuntimeError("empty clip")


def frames_of(seg, vertical):
    """صور من المقطع بالقص نفسه الذي سيظهر به في الفيديو."""
    w, h = (360, 640) if vertical else (640, 360)
    pics = []
    for k, t in enumerate((0.2, 1.8, 3.4)):
        f = seg.with_name(f"{seg.stem}_{w}_{k}.jpg")
        try:
            sh(["ffmpeg", "-y", "-ss", str(t), "-i", str(seg), "-frames:v", "1",
                "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", str(f)])
            pics.append(f.read_bytes())
        except Exception:
            pass
    return pics


photos = {}  # مقاطع الصور المصنوعة لكل (اتجاه، موضوع)
used_photos = {True: set(), False: set()}
MAX_PHOTOS = 8


def photo_segment(subject, vertical):
    """صورة حقيقية للموضوع بدل لقطة لا علاقة لها، وصورة جديدة كل مرة. الحركة تضاف عند التركيب."""
    made = photos.setdefault((vertical, subject), [])
    photo = None
    if len(made) < MAX_PHOTOS:
        try:
            photo = pixabay_photo(subject, vertical=vertical, subject=subject, skip=used_photos[vertical])
        except Exception as e:
            print("photo fallback failed:", str(e)[:100])
    if photo is None:
        return random.choice(made) if made else None
    seg = W / f"photo_{int(vertical)}_{re.sub(r'[^a-z0-9]+', '-', subject.lower())}_{len(made)}.mp4"
    if photo:
        photo.save(W / "photo.jpg", quality=95)
        sh(["ffmpeg", "-y", "-loop", "1", "-i", str(W / "photo.jpg"), "-t", "6", "-r", str(FPS),
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", str(seg)])
    made.append(seg)
    return seg


def pixabay(q, outs, vertical=False, say="", subject=None):
    """يضع لقطة في كل مسار من outs. لا تُقبل لقطة إلا إن أظهرت موضوع الفيديو أو ما يقال في المشهد."""
    subject = (subject or d.get("subject_en") or d.get("thumb_query_en") or q).strip()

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
    for h, _ in chosen:
        h["subject"] = subject
    verified.extend(h for h, _ in chosen if h["id"] not in {v["id"] for v in verified})

    if len(chosen) < need:  # لقطات مقبولة من مشاهد سابقة، بثوانٍ مختلفة
        spare = [h for h in verified if h.get("subject") == subject and h["id"] not in {x["id"] for x, _ in chosen}]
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
    if not segs:  # آخر حل حتى لا يضيع فيديو اليوم
        pool = best([(subject, "all"), (q, "all"), ("science", "all")], need, set()) if d.get("format") != "top_list" else best([(subject, "all")], need, set())
        segs = [seg for h in pool if (seg := cut(h))]
        print("clips: nothing verified, using search results for", subject)
    if not segs:
        raise RuntimeError("no clip found")

    for i, out in enumerate(outs):
        shutil.copy(segs[i % len(segs)], out)


async def tts(t, p):
    """يولّد الصوت ويعيد توقيت كل كلمة (بالثواني) لمزامنة الترجمة."""
    words = []
    com = edge_tts.Communicate(t, VOICE, rate="+0%", boundary="WordBoundary")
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


def silent_gaps(path, limit=1.5):
    """مدد الفراغات الصامتة الأطول من limit ثانية داخل التسجيل."""
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=noise=-40dB:d={limit}",
                        "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    return re.findall(r"silence_duration: ([\d.]+)", r.stderr)


# أطول سكتة نُبقيها (بالثواني): في أول المشهد، وداخل الكلام، وفي آخره
LEAD, PAUSE, TAIL = 0.08, 0.35, 0.15


def tighten(wav, timed, pause=PAUSE):
    """يقص السكتات الطويلة من صوت المشهد ويزيح توقيت الترجمة بالمقدار نفسه."""
    r = subprocess.run(["ffmpeg", "-i", str(wav), "-af", "silencedetect=noise=-35dB:d=0.4", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    with wave.open(str(wav), "rb") as f:
        params, data = f.getparams(), f.readframes(f.getnframes())
    rate, size = params.framerate, params.nchannels * params.sampwidth
    length = len(data) / size / rate
    ends += [length] * (len(starts) - len(ends))  # صمت يمتد إلى نهاية الملف
    cuts = []
    for a, b in zip(starts, ends):
        a, b = max(a, 0.0), min(b, length)
        if a < 0.05:
            x, y = 0.0, b - LEAD
        elif b > length - 0.05:
            x, y = a + TAIL, length
        else:
            x, y = a + pause / 2, b - pause / 2
        if y - x > 0.02:
            cuts.append((x, y))
    if not cuts:
        return timed
    out, pos = [], 0
    for x, y in cuts:
        out.append(data[pos:int(x * rate) * size])
        pos = int(y * rate) * size
    out.append(data[pos:])
    with wave.open(str(wav), "wb") as f:
        f.setparams(params)
        f.writeframes(b"".join(out))

    def move(t):
        return t - sum(max(0.0, min(t, y) - x) for x, y in cuts)

    print(f"trimmed {sum(y - x for x, y in cuts):.2f}s of silence")
    return [(move(a), move(b), w) for a, b, w in timed]


SHORT_PAUSE, SHORT_TARGET = 0.18, 30.0  # ثانية


def short_tempo(seconds):
    """تسريع خفيف لصوت الـShort (6% إلى 15%) حتى يقترب من SHORT_TARGET ويبقى طبيعيًا."""
    factor = min(1.15, max(1.10, seconds / SHORT_TARGET))
    # تسجيل قصير: نخفف التسريع حتى لا ينزل عن حد الجودة (25 ثانية)
    return max(0.90, seconds / 26.0) if seconds / factor < 26.0 else factor


def speed_up(wav, timed, factor):
    """يسرّع الصوت دون تغيير طبقته، ويعدّل توقيت الترجمة بالنسبة نفسها."""
    fast = wav.with_name(wav.stem + "_fast.wav")
    sh(["ffmpeg", "-y", "-i", str(wav), "-af", f"atempo={factor:.3f}", "-ar", "44100", "-ac", "1", str(fast)])
    fast.replace(wav)
    return [(a / factor, b / factor, w) for a, b, w in timed]


gemini_voice = os.environ.get("VOICEENGINE") != "edge"


def whole_narration(scenes, D, model):
    """طلب صوت واحد للفيديو كله (يوفر الحصة المجانية)، ثم تقسيمه على المشاهد."""
    text = "\n\n".join(sc["narration"] for sc in scenes)
    raw, full = D / "gemini.wav", D / "gemini44.wav"
    gemini_tts(text, raw, model)
    length = to_wav(raw, full)
    gaps = silent_gaps(full, limit=3.0)  # السكتات العادية يقصها tighten
    if gaps:  # فراغ طويل جدًا وسط التسجيل: نطلب صوتًا جديدًا
        raise ValueError(f"silent gap in audio: {', '.join(gaps)}s")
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
    """صوت واحد للفيديو كله: لا نخلط بين محركين داخل الفيديو نفسه."""
    global gemini_voice
    for model in TTS_MODELS if gemini_voice else []:
        for attempt in (1, 2):
            try:
                out = whole_narration(scenes, D, model)
                print("voice:", model, f"(attempt {attempt}/2)")
                return out
            except Exception as e:
                print("voice failed", model, f"attempt {attempt}/2:", str(e)[:150])
                if not isinstance(e, ValueError):  # خطأ الخدمة أعاد gemini_tts محاولته أصلًا
                    break
    gemini_voice = False

    out = []
    for i, sc in enumerate(scenes):
        a, wav = D / f"a{i}.mp3", D / f"v{i}.wav"
        timed = retry(lambda: asyncio.run(tts(sc["narration"], a)))
        length = to_wav(a, wav)
        words = sc["narration"].split()
        out.append((wav, timed or fill(words, [None] * len(words), length)))
    print("voice: edge-tts")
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
    base = "Noto Naskh Arabic,{},{},&H00000000,&H80000000,-1,1,{},2,{},60,60,{},-1"
    hook_base = "Noto Naskh Arabic,{},{},&H00000000,&H80000000,-1,1,{},2,8,60,60,{},-1"
    head = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]", fmt,
        "Style: Sub," + base.format(size, "&H00FFFFFF", outline, 2, margin),
        "Style: Hook," + hook_base.format(int(size * 1.15), "&H0000DDFF", outline + 2, 140), "",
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
            if i == 0:  # السطر الجديد يظهر بحركة "قفزة" خفيفة تشد العين
                line = "{\\fscx82\\fscy82\\t(0,120,\\fscx100\\fscy100)}" + line
            events.append((t0 + a, t0 + b, "Sub", line))
    return events


def audio_missing(path):
    """ثوانٍ من الخط الزمني للصوت بلا عينات (فجوات يسمعها المشاهد صمتًا)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=duration,nb_frames,sample_rate", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    a = json.loads(r.stdout)["streams"][0]
    return float(a["duration"]) - int(a["nb_frames"]) * 1024 / int(a["sample_rate"])


def make_ambient_bed(path, duration=12.0):
    """Generate a quiet, original instrumental pad when no licensed music file is supplied."""
    rate = 44100
    count = int(rate * duration)
    samples = array.array("h")
    notes = (110.0, 146.83, 164.81, 220.0)
    for i in range(count):
        t = i / rate
        fade = min(1.0, t / 1.2, (duration - t) / 1.2)
        swell = 0.72 + 0.28 * math.sin(2 * math.pi * 0.055 * t)
        value = sum(math.sin(2 * math.pi * hz * t) for hz in notes) / len(notes)
        value += 0.22 * math.sin(2 * math.pi * 329.63 * t)
        samples.append(int(max(-1.0, min(1.0, value * 0.018 * max(0.0, fade) * swell)) * 32767))
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(samples.tobytes())


def make_transition_sfx(path, positions, duration):
    """Create soft original transition ticks, synchronized to visual cuts."""
    rate = 44100
    count = max(1, int(rate * max(0.1, duration)))
    samples = array.array("h", [0]) * count
    tick_len = int(0.16 * rate)
    for at in positions:
        start = max(0, int(float(at) * rate))
        end = min(count, start + tick_len)
        span = max(1, end - start)
        for j in range(span):
            x = j / span
            t = j / rate
            envelope = math.sin(math.pi * x) ** 2
            phase = 2 * math.pi * (1750.0 * t - 1050.0 * t * t)
            sample = int(0.032 * 32767 * envelope * math.sin(phase))
            value = samples[start + j] + sample
            samples[start + j] = max(-32768, min(32767, value))
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(samples.tobytes())


def mux(D, final):
    """Mix clean narration, very quiet music and subtle cut-synchronized SFX."""
    sound, picture = D / "sound.m4a", D / "picture.mp4"
    ambient = D / "ambient.wav"
    if not os.path.exists("music.mp3"):
        make_ambient_bed(ambient)
        music_path = ambient
        music_volume = "1.0"
    else:
        music_path = pathlib.Path("music.mp3")
        music_volume = "0.045"

    cmd = ["ffmpeg", "-y", "-i", str(D / "voice.wav"),
           "-stream_loop", "-1", "-i", str(music_path)]
    filters = [
        "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[voice]",
        f"[1:a]volume={music_volume}[music]",
    ]
    mix_inputs = ["[voice]", "[music]"]
    sfx_path = D / "transitions.wav"
    if sfx_path.is_file():
        cmd += ["-i", str(sfx_path)]
        filters.append("[2:a]volume=0.75[sfx]")
        mix_inputs.append("[sfx]")

    filters.append(
        "".join(mix_inputs)
        + f"amix=inputs={len(mix_inputs)}:duration=first:normalize=0,alimiter=limit=0.95[a]"
    )
    sh(cmd + ["-filter_complex", ";".join(filters), "-map", "[a]", "-ar", "44100",
              "-c:a", "aac", "-b:a", "192k", str(sound)])

    # Burn captions into a full-bleed picture stream, then mux without re-encoding.
    sh(["ffmpeg", "-y", "-i", str(D / "full.mp4"), "-an", "-vf", f"ass={D}/subs.ass",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(picture)])
    sh(["ffmpeg", "-y", "-i", str(picture), "-i", str(sound), "-map", "0:v", "-map", "1:a",
        "-c", "copy", "-movflags", "+faststart", final])
    missing = audio_missing(final)
    print(f"{final}: audio missing {missing:.2f}s")
    if missing > 0.5:
        raise RuntimeError(f"audio has holes: {missing:.1f}s missing")


def build_video(scenes, tag, w, h, style, per_chunk, cut, hook=None):
    D = W / tag
    D.mkdir(exist_ok=True)
    short = tag == "short"
    if short and abs((w / max(h, 1)) - (9 / 16)) > 0.015:
        raise ValueError("Shorts must be rendered full-bleed at a 9:16 aspect ratio")
    cut = min(float(cut), 2.8)  # no visual segment may remain unchanged for more than 2.8s
    if short:
        cut = min(cut, 2.5)
    events, starts, videos, audios, t0 = [], [], [], [], 0.0
    sfx_times = []
    parts = [(raw, tighten(raw, timed, SHORT_PAUSE if short else PAUSE)) for raw, timed in narrate(scenes, D)]
    factor = short_tempo(sum(dur(raw) for raw, _ in parts)) if short else 1.10
    parts = [(raw, speed_up(raw, timed, factor)) for raw, timed in parts]
    print(f"voice tempo: x{factor:.2f}")
    for i, (sc, (raw, timed)) in enumerate(zip(scenes, parts)):
        if i == 0:
            sfx_times.append(0.35)
        else:
            sfx_times.append(t0)
        aw = D / f"p{i}.wav"
        voice = dur(raw)
        # شاشة النهاية 6 ثوانٍ على الأقل، لتتسع لزر الاشتراك الذي يضاف من يوتيوب
        frames = int(max(voice + 0.12, 6 if sc.get("outro") else 0) * FPS) + 1
        L = frames / FPS
        # صمت قصير في نهاية المشهد، بطول يطابق إطارات الصورة تمامًا
        sh(["ffmpeg", "-y", "-i", str(raw), "-af", "apad", "-t", f"{L:.5f}", str(aw)])
        audios.append(f"file '{aw.name}'")

        # المشاهدون يبدأون المغادرة بين الثانية 6 و12: لقطات أسرع في افتتاح الـShort
        step = cut * 0.6 if short and i == 0 else cut
        n = max(1, math.ceil(L / step))
        clips = [D / f"c{i}_{j}.mp4" for j in range(n)]
        pixabay(sc["visual_query_en"], clips, vertical=h > w, say=sc["narration"],
                subject=sc.get("subject_en"))
        for j, c in enumerate(clips):
            if j:
                sfx_times.append(t0 + (frames * j / n) / FPS)
            o = D / f"s{i}_{j}.mp4"
            count = frames * (j + 1) // n - frames * j // n
            # تقريب أو إبعاد بطيء بالتناوب، مع تحسين خفيف للألوان
            amp = 0.14 if short else 0.08  # حركة أوضح في الـShort، خاصة للصور الثابتة
            zoom = f"(1+{amp}*{'n' if j % 2 == 0 else f'max(0,{count}-n)'}/{count})"
            sh(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(c), "-an",
                "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
                       f"fps={FPS},scale=w='2*trunc({w}*{zoom}/2)':h='2*trunc({h}*{zoom}/2)':eval=frame,"
                       f"crop={w}:{h},eq=contrast=1.05:saturation=1.12,format=yuv420p",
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
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(D / "audios.txt"), "-c", "copy", str(D / "voice.wav")])
    ass_file(D / "subs.ass", events, w, h, style)
    make_transition_sfx(D / "transitions.wav", sfx_times, t0)

    final = f"final_{tag}.mp4"
    mux(D, final)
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
    import io
    from PIL import Image
    from google.genai import types
    # Prefer the current supported Gemini image models explicitly. Model-list metadata may
    # omit supported_actions for image models, so discovery alone can silently skip them.
    names = []
    if os.environ.get("IMAGEMODEL"):
        names.append(os.environ["IMAGEMODEL"])
    names.extend(["gemini-nano-banana-3", "gemini-3-pro-image",
                  "gemini-3.1-flash-image", "gemini-3.1-flash-lite-image"])
    try:
        for mo in client.models.list():
            n = mo.name.replace("models/", "")
            acts = getattr(mo, "supported_actions", None) or []
            if ("generateContent" in acts or "image" in n or "nano-banana" in n) and (
                    "image" in n or "nano-banana" in n) and n not in names:
                names.append(n)
    except Exception as e:
        print("list image models failed:", e)
    names = list(dict.fromkeys(names))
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
            print("art failed", n, str(e)[:150])
    return None

def best_photo(hits, subject):
    """Let the approved vision router rank candidate thumbnail photos."""
    if not hits:
        return None
    try:
        from google.genai import types
        hits = hits[:6]
        parts = [
            "Topic of a science video (Arabic): " + subject
            + ". Which photo works best as its thumbnail background? It must clearly show the main "
            "thing the topic names, large and close up, on a simple uncluttered background that stays "
            "readable on a small phone screen, without text, green screen or unrelated objects. "
            'Reply with JSON only: {"best": number, starting at 0}'
        ]
        for hit in hits:
            pic = requests.get(hit["previewURL"], timeout=60)
            pic.raise_for_status()
            parts.append(types.Part.from_bytes(data=pic.content, mime_type="image/jpeg"))
        response, used_model = router.generate_content(
            parts, preferred_model=m, config={"response_mime_type": "application/json"}
        )
        index = int(json.loads(response.text)["best"])
        print("photo pick used", used_model)
        return hits[index] if 0 <= index < len(hits) else hits[0]
    except Exception as exc:
        print("photo pick skipped:", str(exc)[:150])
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
               vertical=False, subject=None, background_image=None, background_url=None,
               background_center=(0.5, 0.5), background_mode=None):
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
    if background_image:
        try:
            source_image = Image.open(background_image).convert("RGB")
            img = ImageOps.fit(source_image, (W_, H_))
            img = ImageEnhance.Contrast(img).enhance(1.08)
            img = ImageEnhance.Color(img).enhance(1.12)
            print("AI-selected video frame accepted:", background_image)
        except Exception as e:
            print("selected video frame unavailable:", type(e).__name__, str(e)[:150])
            img = None
    if img is None and background_url:
        try:
            import io
            for attempt in range(5):  # Wikimedia يرد 429 عند تتابع الطلبات
                response = requests.get(
                    background_url,
                    headers={"User-Agent": "DailyScienceThumbnailRenderer/1.0 (https://github.com/Am6i7/daily-science)"},
                    timeout=60,
                )
                if response.status_code != 429 or attempt == 4:
                    break
                time.sleep(30 * (attempt + 1))
            response.raise_for_status()
            source_image = Image.open(io.BytesIO(response.content)).convert("RGB")
            if background_mode == "lower":  # العنصر أسفل العنوان فلا يغطيه النص
                part_h = int(H_ * 0.66)
                part = ImageOps.fit(source_image, (W_, part_h), centering=background_center)
                img = Image.new("RGB", (W_, H_), source_image.getpixel((source_image.width // 2, 2)))
                mask = Image.linear_gradient("L").resize((W_, 200))
                full = Image.new("L", (W_, part_h), 255)
                full.paste(mask, (0, 0))
                img.paste(part, (0, H_ - part_h), full)
            elif background_mode == "white_disk":  # قرص الشمس بالضوء الأبيض، كاملًا على خلفية سوداء
                size = int(H_ * 0.56)
                disk = ImageOps.grayscale(source_image)
                disk = disk.point(lambda v: 0 if v < 30 else min(255, int(v * 1.6))).convert("RGB")
                disk.thumbnail((size, size))
                img = Image.new("RGB", (W_, H_), (0, 0, 0))
                img.paste(disk, ((W_ - disk.width) // 2, H_ - disk.height - 8))
            else:
                img = ImageOps.fit(source_image, (W_, H_), centering=background_center)
            img = ImageEnhance.Contrast(img).enhance(1.08)
            img = ImageEnhance.Color(img).enhance(1.12)
            print("verified source background OK:", background_url)
        except Exception as e:
            print("source background failed:", type(e).__name__, str(e)[:180])
            if os.environ.get("THUMBNAIL_RENDER_ONLY") == "true":
                raise RuntimeError("Approved source image could not be downloaded; refusing fallback") from e
    if img is None and art_prompt:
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
        raise RuntimeError("No topic-matched thumbnail background found; refusing unrelated video-frame fallback")

    # لا نقص الجملة من وسطها (كان يظهر "هل يؤثر القمر على")، ولا ننتهي بحرف معلّق
    words = title.split()
    if not 2 <= len(words) <= 3:
        raise ValueError("Thumbnail text must contain exactly 2–3 Arabic words")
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
        y0 = 140 if vertical else 20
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

    for quality in (92, 85, 75, 65):
        img.save(out, "JPEG", quality=quality)
        if os.path.getsize(out) < 2_000_000:
            break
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


PUBLISH_NOW = os.environ.get("PUBLISH_NOW") == "true"


def publish_status(not_before=None, slot="long"):
    """Schedule long videos or Shorts in their separate daily Yemen-time slots."""
    status = youtube_status(
        privacy=os.environ.get("PRIVACY") or "public",
        not_before=not_before,
        slot=slot,
    )
    # تعويض يوم فائت: الفيديو الطويل يُنشر بعد 15 دقيقة بدل موعد الغد
    if PUBLISH_NOW and not_before is None and status.get("publishAt"):
        soon = datetime.now(timezone.utc) + timedelta(minutes=15)
        status["publishAt"] = soon.strftime("%Y-%m-%dT%H:%M:%SZ")
    if status.get("publishAt"):
        print("scheduled for", status["publishAt"])
    return status


def upload(yt, path, title, description, tags, loc=None, status=None):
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
            "status": status or publish_status(),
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
if not DRY_RUN:
    creds = Credentials(None, refresh_token=os.environ["YTREFRESH"],
                        client_id=os.environ["YTCLIENTID"],
                        client_secret=os.environ["YTCLIENTSECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    yt = build("youtube", "v3", credentials=creds)

# نهاية الفيديو الطويل: دعوة للاشتراك بصوت المعلّق نفسه (لا تضاف للـShort حتى يبقى حلقة متصلة)
outro = {"narration": "اشْتَرِكُوا فِي الْقَنَاةِ، وَفَعِّلُوا الْجَرَسَ، لِيَصِلَكُمْ كُلُّ جَدِيدٍ.",
         "visual_query_en": d.get("subject_en") or d.get("thumb_query_en") or d["scenes"][-1]["visual_query_en"],
         "outro": True}
long_path, starts, total, desc, desc_en = None, [], 0, "", None
if not SHORT_FOR:
    long_path, starts, total = build_video(d["scenes"] + [outro], "long", 1280, 720, LONG_STYLE, 5, cut=4.0)
    quality_results.append(audit_media(long_path, "long"))
    write_quality_report(quality_results)
    if not quality_results[-1]["passed"]:
        raise QualityGateError("Long video quality gate failed: " + "; ".join(quality_results[-1]["errors"]))
    desc = (ensure_hashtags(d["description"], d.get("tags")) + chapters(d["scenes"], starts, total) + "\n\n"
            + format_source_records(d.get("sources", [])) + "\n\nمقاطع الفيديو: " + CREDITS)
    desc_en = None
    if d.get("description_en"):
        desc_en = (d["description_en"] + "\n\n" + format_source_records(d.get("sources", []))
                   + "\n\nVideo clips: " + CREDITS)


def queue_thumb(vid, path):
    """يحفظ الصورة ليرفعها workflow الصور لاحقًا."""
    pathlib.Path("thumbs_approved").mkdir(exist_ok=True)
    shutil.copy(path, f"thumbs_approved/{vid}.jpg")
    pending = pathlib.Path("thumbs_pending.txt")
    ids = pending.read_text().split() if pending.exists() else []
    # الأحدث أولًا: المشاهدات تأتي في الساعات الأولى
    pending.write_text("".join(v + "\n" for v in [vid] + [i for i in ids if i != vid]))
    print("thumbnail queued for", vid)

def select_best_thumbnail_frame(video_path, topic, vertical=False):
    """Select a relevant frame using the approved multimodal router."""
    video_path = pathlib.Path(video_path)
    if not video_path.is_file():
        print("thumbnail frame selection skipped: source video missing")
        return None
    try:
        total = dur(video_path)
        if total < 1:
            return None
    except Exception as exc:
        print("thumbnail frame duration unavailable:", str(exc)[:120])
        return None

    folder = W / "thumbnail_candidates" / ("short" if vertical else "long")
    folder.mkdir(parents=True, exist_ok=True)
    candidate_count = min(18, max(6, int(total / 3)))
    frames = []
    width = 720 if vertical else 1280
    for i in range(candidate_count):
        at = total * (i + 0.5) / candidate_count
        frame = folder / f"candidate_{i:02d}.jpg"
        frame.unlink(missing_ok=True)
        try:
            sh([
                "ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.3f}", "-i", str(video_path),
                "-frames:v", "1", "-vf", f"scale={width}:-2:flags=lanczos", str(frame)
            ])
            if frame.is_file() and frame.stat().st_size > 5000:
                frames.append(frame)
        except Exception as exc:
            print("thumbnail candidate failed:", i, str(exc)[:100])
    if not frames:
        return None

    try:
        from google.genai import types
        parts = [
            "You are selecting one YouTube thumbnail frame for a science video. "
            f"Topic: {topic}. Choose the frame that most clearly and immediately communicates this exact topic. "
            "Prefer one large, recognizable subject, a strong single focal point, clear lighting and visual contrast. "
            "Reject blurry, dark, transitional, obstructed or confusing frames. "
            "Do not choose a frame merely because it is colorful. "
            'Return JSON only: {"best": integer index starting at 0}.'
        ]
        for i, frame in enumerate(frames):
            parts.append(f"Candidate {i}:")
            parts.append(types.Part.from_bytes(data=frame.read_bytes(), mime_type="image/jpeg"))
        response, used_model = router.generate_content(
            parts, preferred_model=m, config={"response_mime_type": "application/json"}
        )
        chosen = int(json.loads(response.text).get("best", -1))
        if 0 <= chosen < len(frames):
            print("thumbnail frame selected:", chosen, "of", len(frames), "using", used_model)
            return frames[chosen]
    except Exception as exc:
        print("thumbnail frame ranking unavailable:", str(exc)[:180])
    return None


def thumbnail():
    queries = [d.get("thumb_query_en")] + [sc["visual_query_en"] for sc in d["scenes"][:3]]
    frame = select_best_thumbnail_frame(LONG / "full.mp4", d["topic"])
    return make_thumb(d.get("thumb_text") or d["title"],
                      art_prompt=d.get("thumb_art_prompt"), accent=d.get("thumb_accent"),
                      photo_query=queries, subject=d["topic"], background_image=frame)


def short_thumbnail(sd):
    queries = [d.get("thumb_query_en")] + [sc["visual_query_en"] for sc in sd["scenes"][:3]]
    frame = select_best_thumbnail_frame(W / "short" / "full.mp4", d["topic"], vertical=True)
    subject = d.get("subject_en") or d["topic"]
    art_prompt = (
        f"Vertical 9:16 cinematic photorealistic close-up of {subject}, "
        "one clear recognizable subject, dramatic side lighting, vivid contrast, "
        "deep dark background, keep the upper third uncluttered for a short title, "
        "no text, no letters, no logos, no watermark."
    )
    return make_thumb(sd.get("thumb_text") or d.get("thumb_text") or d["title"], out="thumb_short.jpg",
                      art_prompt=art_prompt, accent=d.get("thumb_accent"), photo_query=queries,
                      vertical=True, subject=d["topic"], background_image=frame)


def short_video(sd):
    return build_video(sd["scenes"], "short", 1080, 1920, SHORT_STYLE, 3, cut=2.4, hook=sd.get("hook_text"))[0]


sd = d.get("short")
short_path = None
if sd and sd.get("scenes"):
    try:
        short_path = short_video(sd)
        short_check = audit_media(short_path, "short")
    except Exception as e:  # خلل في صنع الـShort لا يمنع نشر الفيديو الطويل
        print("short build failed:", str(e)[:300])
        short_check = {"kind": "short", "blocking": False, "passed": False,
                       "errors": [str(e)[:300]], "warnings": []}
    short_check["blocking"] = False  # خلل الـShort يلغيه وحده ولا يضيّع الفيديو الطويل
    quality_results.append(short_check)
    write_quality_report(quality_results)
    if not short_check["passed"]:
        print("short rejected by quality gate:", "; ".join(short_check["errors"]))
        short_path, sd = None, None

# Pre-generate and inspect thumbnails before any video is uploaded.
cover = None
short_cover = None
try:
    cover = None if SHORT_FOR else thumbnail()
    if cover:
        thumb_check = audit_thumbnail(cover, vertical=False)
        quality_results.append(thumb_check)
        write_quality_report(quality_results)
        if not thumb_check["passed"]:
            print("thumbnail failed technical QA:", thumb_check["errors"])
            cover = None
except Exception as e:
    print("thumbnail generation skipped:", str(e)[:200])
    cover = None

if sd and short_path:
    try:
        short_cover = short_thumbnail(sd)
        thumb_check = audit_thumbnail(short_cover, vertical=True)
        quality_results.append(thumb_check)
        write_quality_report(quality_results)
        if not thumb_check["passed"]:
            print("Short thumbnail failed technical QA:", thumb_check["errors"])
            short_cover = None
    except Exception as e:
        print("Short thumbnail generation skipped:", str(e)[:200])
        short_cover = None

if SHORT_FOR and short_path is None:
    raise QualityGateError("Short-only run produced no acceptable Short")
if cover is None and not DRY_RUN and not SHORT_FOR:
    raise QualityGateError("No topic-matched long-form thumbnail was generated; refusing to upload without a designed cover")
if short_path is not None and short_cover is None and not DRY_RUN:
    raise QualityGateError("No topic-matched Short thumbnail was generated; refusing to upload without a designed Short cover")

if DRY_RUN:
    pathlib.Path("metadata.json").write_text(
        json.dumps({**d, "final_description": desc, "quality_report": quality_results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("thumbnail:", cover or "not generated")
    if short_path:
        print("short:", short_path)
    print("DRY RUN: nothing was uploaded")
    raise SystemExit(0)

if SHORT_FOR:
    resp, long_go_live = {"id": SHORT_FOR}, datetime.now(timezone.utc)
else:
    sources = format_source_records(d.get("sources", []))
    long_loc = add_langs(localized(d["title"], desc, d.get("title_en"), desc_en), d["title"], desc, d,
                         {"es": "\n\nFuentes: " + sources + "\n\nVídeos: " + CREDITS,
                          "pt": "\n\nFontes: " + sources + "\n\nClipes de vídeo: " + CREDITS})
    long_status = publish_status()
    resp = upload(yt, long_path, d["title"], desc, d.get("tags", [])[:15],
                  loc=long_loc, status=long_status)
    long_go_live = publication_time(long_status)
    print("long planned go-live:", long_go_live.isoformat())
    print("long video uploaded:", resp["id"])
    hist.append(d["topic"])
    json.dump(hist, open("topics.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if cover:
        try:
            yt.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(cover)).execute()
            print("thumbnail OK")
        except Exception as e:
            print("thumbnail upload failed:", e)
            queue_thumb(resp["id"], cover)
    else:
        print("thumbnail unavailable; YouTube default thumbnail will remain")

if sd and sd.get("scenes"):
    try:
        s_title = re.sub(r"\s*#\S+", "", sd.get("title") or d["title"]).strip()[:88] + " #Shorts"
        s_desc = (ensure_hashtags(sd.get("description") or d["description"], d.get("tags")) + "\n\nالفيديو الكامل: https://youtu.be/"
                  + resp["id"] + "\n\n#Shorts\n\nمقاطع الفيديو: " + CREDITS)
        s_tags = d.get("tags", [])[:10] + ["Shorts"]
        s_loc = None
        if sd.get("title_en") and sd.get("description_en"):
            s_loc = localized(s_title, s_desc, sd["title_en"].replace("#Shorts", "").strip()[:88] + " #Shorts",
                              ensure_hashtags(sd["description_en"], d.get("tags"), arabic=False) + "\n\nFull video: https://youtu.be/" + resp["id"]
                              + "\n\n#Shorts\n\nVideo clips: " + CREDITS)
        link = ": https://youtu.be/" + resp["id"] + "\n\n#Shorts\n\n"
        s_loc = add_langs(s_loc, s_title, s_desc, sd,
                          {"es": "\n\nVideo completo" + link + "Videos: " + CREDITS,
                           "pt": "\n\nVídeo completo" + link + "Vídeos: " + CREDITS}, " #Shorts")
        short_status = publish_status(not_before=long_go_live + timedelta(hours=3), slot="short")
        sr = upload(yt, short_path, s_title, s_desc, s_tags, loc=s_loc, status=short_status)
        print("short uploaded:", sr["id"], "| planned go-live:", short_status.get("publishAt", "not scheduled by privacy setting"))
        if short_cover:
            try:  # يوتيوب يقبل صورة الـShort بعد اكتمال معالجته
                time.sleep(180)
                yt.thumbnails().set(videoId=sr["id"], media_body=MediaFileUpload(short_cover)).execute()
                print("short thumbnail OK")
            except Exception as e:
                print("short thumbnail upload failed:", e)
                queue_thumb(sr["id"], short_cover)
        else:
            print("Short thumbnail unavailable; YouTube default thumbnail will remain")
    except Exception as e:
        print("short failed:", e)
else:
    print("no short in model output")
