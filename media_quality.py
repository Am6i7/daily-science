"""Pre-publication checks for Daily Science video and script assets.

This gate checks measurable file properties. It cannot verify scientific truth,
visual relevance, spoken-word accuracy, or viewer experience; those remain review tasks.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any
from datetime import datetime, timezone

from source_verification import validate_source_records


class QualityGateError(RuntimeError):
    pass


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, errors="replace")


def _words(text: str) -> int:
    return len(str(text or "").split())


def _plain_text(text: str) -> str:
    text = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", str(text or ""))
    text = text.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي"}))
    return re.sub(r"\s+", " ", text).strip().lower()


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[.!؟?؛\n]+", str(text or "")) if part.strip()]


def ensure_hashtags(text: str, tags: list | None, arabic: bool = True, count: int = 3) -> str:
    """يضمن وجود ثلاثة هاشتاقات للموضوع في الوصف، ويكملها من الوسوم إن نقصت."""
    text = str(text or "").rstrip()
    have = [h for h in re.findall(r"#(\w+)", text) if h.lower() != "shorts"]
    seen = {h.lower() for h in have}
    added: list[str] = []
    for tag in tags or []:
        if len(have) + len(added) >= count:
            break
        word = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", str(tag))
        word = re.sub(r"[^\w]+", "_", word).strip("_")
        if bool(re.search(r"[\u0600-\u06FF]", word)) != arabic:
            continue
        if len(word) < 2 or word.lower() in seen or word.lower() == "shorts":
            continue
        seen.add(word.lower())
        added.append("#" + word)
    return f"{text}\n{' '.join(added)}" if added else text


def _repeated_sentence_errors(groups: list[tuple[str, list[dict[str, Any]]]]) -> list[str]:
    errors: list[str] = []
    for label, scenes in groups:
        seen: dict[str, int] = {}
        for scene_index, scene in enumerate(scenes, 1):
            if not isinstance(scene, dict):
                continue
            for sentence in _sentences(scene.get("narration", "")):
                normalized = _plain_text(sentence)
                if _words(normalized) < 5:
                    continue
                if normalized in seen:
                    errors.append(
                        f"{label}: جملة مكررة في المشهدين {seen[normalized]} و{scene_index}"
                    )
                else:
                    seen[normalized] = scene_index
    return errors


def _weak_opening(narration: str) -> str | None:
    """Require a direct, compact opening sentence of four to six words."""
    plain = _plain_text(narration)
    first = _sentences(plain)[0] if _sentences(plain) else plain
    count = _words(first)
    if not 4 <= count <= 6:
        return f"أول جملة في الـShort يجب أن تكون 4–6 كلمات؛ الحالية {count}"
    if re.match(
        r"(مرحبا|مرحباً|اهلا|أهلا|السلام عليكم|اليوم|في هذا|في هذه|هل تعلم|هل تعرف|"
        r"هل تصدق|تخيل|تخيّل|لنبدأ|دعونا)",
        first,
    ):
        return "افتتاح الـShort يحتوي تحية أو مقدمة؛ ابدأ بالسؤال أو الحقيقة مباشرة"
    return None


WHAT_IF_STAGES = (
    "premise",
    "immediate_effect",
    "secondary_effect",
    "systemic_consequence",
)
WHAT_IF_CONFIDENCE = {"established", "model_based", "speculative"}


def _what_if_chain_errors(data: dict[str, Any], scene_count: int) -> list[str]:
    if data.get("format") != "what_if":
        if data.get("what_if_chain") not in (None, []):
            return ["what_if_chain يجب أن تكون فارغة عندما لا يكون النمط what_if"]
        return []
    chain = data.get("what_if_chain")
    if not isinstance(chain, list) or len(chain) != 4:
        return ["نمط ماذا لو؟ يتطلب أربع مراحل سببية مرتبة داخل what_if_chain"]
    errors: list[str] = []
    previous_scene = 0
    for index, (item, expected_stage) in enumerate(zip(chain, WHAT_IF_STAGES), 1):
        if not isinstance(item, dict):
            errors.append(f"مرحلة ماذا لو؟ رقم {index} غير صالحة")
            continue
        if item.get("stage") != expected_stage:
            errors.append(f"ترتيب مراحل ماذا لو؟ غير صحيح عند المرحلة {index}")
        scene_index = item.get("scene_index")
        if isinstance(scene_index, bool) or not isinstance(scene_index, int) or not 1 <= scene_index <= scene_count:
            errors.append(f"مرحلة ماذا لو؟ رقم {index} يجب أن ترتبط بمشهد موجود")
        elif scene_index <= previous_scene:
            errors.append("مشاهد سلسلة ماذا لو؟ يجب أن تكون متتابعة بترتيب تصاعدي")
        else:
            previous_scene = scene_index
        if _words(item.get("cause")) < 6 or _words(item.get("effect")) < 6:
            errors.append(f"مرحلة ماذا لو؟ رقم {index} تحتاج سببًا ونتيجة محددين")
        if item.get("confidence") not in WHAT_IF_CONFIDENCE:
            errors.append(f"درجة اليقين في مرحلة ماذا لو؟ رقم {index} غير صالحة")
    return errors


def _top_list_errors(data: dict[str, Any], scenes: list, short_scenes: list) -> list[str]:
    """Every creature needs its own footage subject and its own reference."""
    errors: list[str] = []
    subjects = [str(s.get("subject_en") or "").strip().lower() if isinstance(s, dict) else ""
                for s in scenes + short_scenes]
    if not all(subjects):
        errors.append("نمط القائمة: كل مشهد (في الطويل والشورت) يحتاج subject_en باسم الكائن")
    if len(set(filter(None, subjects[:len(scenes)]))) != 4:
        errors.append("نمط القائمة: يجب أن يعرض الفيديو أربعة كائنات مختلفة بالضبط")
    if len(data.get("sources") or []) != 4:
        errors.append("نمط القائمة: يلزم أربعة مراجع، مرجع لكل كائن")
    return errors


def audit_script(data: dict[str, Any], expected_format: str | None = None) -> dict[str, Any]:
    """Strict pre-TTS gate for script length, hook, repetition and packaging."""
    errors: list[str] = []
    warnings: list[str] = []
    fixable: list[str] = []
    scenes = data.get("scenes") or []
    short = data.get("short") or {}
    short_scenes = short.get("scenes") or []
    long_words = sum(_words(x.get("narration")) for x in scenes if isinstance(x, dict))
    short_words = sum(_words(x.get("narration")) for x in short_scenes if isinstance(x, dict))

    if not str(data.get("title") or "").strip():
        errors.append("العنوان العربي مفقود")
    elif len(str(data["title"])) > 70:
        fixable.append(f"العنوان العربي يتجاوز 70 حرفًا؛ الحالي {len(str(data['title']))}")
    if not str(data.get("description") or "").strip():
        errors.append("وصف الفيديو مفقود")
    if not str(data.get("topic") or "").strip():
        errors.append("موضوع الفيديو مفقود")
    allowed_formats = {"what_if", "unusual_creature", "myth_busting", "everyday_technology", "top_list"}
    if data.get("format") not in allowed_formats:
        errors.append("حقل format ليس واحدًا من الأنماط العلمية المعتمدة")
    elif expected_format is not None and data.get("format") != expected_format:
        errors.append(f"النمط لا يطابق النمط الإلزامي لهذه الجولة: {expected_format}")
    errors.extend(_what_if_chain_errors(data, len(scenes)))
    if data.get("format") == "top_list":
        errors.extend(_top_list_errors(data, scenes, short_scenes))

    if len(scenes) < 6 or len(scenes) > 14:
        errors.append(f"عدد مشاهد الفيديو الطويل يجب أن يكون 8–10؛ الحالي {len(scenes)}")
    elif not 8 <= len(scenes) <= 10:
        fixable.append(f"عدد مشاهد الفيديو الطويل يجب أن يكون 8–10؛ الحالي {len(scenes)}")
    if long_words < 150 or long_words > 500:
        errors.append(f"عدد كلمات الفيديو الطويل خارج النطاق القابل للإصلاح؛ الحالي {long_words}")
    elif not 240 <= long_words <= 300:
        fixable.append(f"عدد كلمات سرد الفيديو الطويل يجب أن يكون 240–300؛ الحالي {long_words}")

    source_records = data.get("sources") or []
    errors.extend(validate_source_records(source_records))
    sources = len(source_records)
    if not 8 <= len(data.get("tags") or []) <= 15:
        fixable.append("عدد الوسوم يجب أن يكون 8–15")

    thumb_text = str(data.get("thumb_text") or "").strip()
    if not 2 <= _words(thumb_text) <= 3:
        fixable.append("نص الصورة المصغرة يجب أن يتكون من كلمتين إلى 3 كلمات")
    elif _plain_text(thumb_text) in _plain_text(data.get("title", "")):
        fixable.append("نص الصورة المصغرة يكرر جزءًا من العنوان؛ اجعله مكمّلًا لا نسخة منه")

    for i, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict) or not str(scene.get("narration") or "").strip():
            errors.append(f"سرد المشهد الطويل {i} مفقود")
            continue
        query_words = _words(scene.get("visual_query_en"))
        if not 2 <= query_words <= 4:
            warnings.append(f"وصف اللقطة الإنجليزية للمشهد {i} يحتاج 2–4 كلمات")

    if short_scenes:
        if len(short_scenes) < 3 or short_words < 30 or short_words > 110:
            errors.append(f"الشورت يجب أن يكون 4 مشاهد و55–70 كلمة؛ الحالي {len(short_scenes)} و{short_words}")
        elif len(short_scenes) != 4 or not 55 <= short_words <= 70:
            fixable.append(f"الشورت يجب أن يكون 4 مشاهد و55–70 كلمة؛ الحالي {len(short_scenes)} مشاهد و{short_words} كلمة")

        short_title = str(short.get("title") or "").replace("#Shorts", "").strip()
        if not short_title:
            fixable.append("عنوان الشورت مفقود")
        elif len(short_title) > 60:
            fixable.append("عنوان الشورت يتجاوز 60 حرفًا قبل وسم Shorts")

        opening = short_scenes[0].get("narration") if isinstance(short_scenes[0], dict) else ""
        if weak := _weak_opening(opening):
            fixable.append(weak)

        hook = str(short.get("hook_text") or "").strip()
        if not 4 <= _words(hook) <= 6:
            fixable.append("Hook الشورت يجب أن يتكون من 4–6 كلمات")

        short_thumb = str(short.get("thumb_text") or "").strip()
        if not 2 <= _words(short_thumb) <= 3:
            fixable.append("نص صورة الشورت المصغرة يجب أن يتكون من كلمتين إلى 3 كلمات")
        elif _plain_text(short_thumb) in _plain_text(short_title):
            fixable.append("نص صورة الشورت يكرر العنوان؛ استخدم عبارة تكمله")

        last_narration = str(short_scenes[-1].get("narration") or "") if isinstance(short_scenes[-1], dict) else ""
        if not re.search(r"[؟?][\s\"'»)]*$", last_narration):
            fixable.append("آخر جملة في الشورت يجب أن تنتهي بسؤال ذكي يدعو للتعليق")

        for i, scene in enumerate(short_scenes, 1):
            if not isinstance(scene, dict) or not str(scene.get("narration") or "").strip():
                errors.append(f"سرد مشهد الشورت {i} مفقود")
                continue
            query_words = _words(scene.get("visual_query_en"))
            if not 2 <= query_words <= 4:
                warnings.append(f"وصف لقطة الشورت {i} يحتاج 2–4 كلمات")
    else:
        fixable.append("سيناريو الشورت غير موجود")

    errors.extend(_repeated_sentence_errors([("الفيديو الطويل", scenes), ("الشورت", short_scenes)]))

    return {
        "kind": "script",
        "blocking": True,
        "passed": not errors and not fixable,
        "errors": errors,
        "warnings": warnings + fixable,
        "fixable": fixable,
        "metrics": {
            "longSceneCount": len(scenes),
            "longWordCount": long_words,
            "shortSceneCount": len(short_scenes),
            "shortWordCount": short_words,
            "sourceCount": sources,
            "whatIfChainCount": len(data.get("what_if_chain") or []) if isinstance(data.get("what_if_chain"), list) else 0,
            "tagCount": len(data.get("tags") or []),
            "shortHookWordCount": _words(short.get("hook_text", "")),
            "thumbnailTextWordCount": _words(thumb_text),
        },
        "limitations": [
            "الفحص الآلي يكتشف الجمل المكررة حرفيًا بعد تطبيع التشكيل وبعض اختلافات الهمزات، ولا يضمن اكتشاف كل إعادة صياغة معنوية.",
            "الفحص لا يثبت صحة الادعاءات العلمية أو المصادر؛ يلزم تدقيق علمي للمراجع والمضمون.",
            "عدّ الكلمات آلي بحسب المسافات وقد يختلف عن عدّ الكلمات اللغوي.",
        ],
    }


def _parse_seconds(value: str | None) -> float | None:
    try:
        if not value or value == "N/A":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_rate(value: str | None) -> float | None:
    try:
        if not value or value == "N/A":
            return None
        if "/" in value:
            a, b = value.split("/", 1)
            return float(a) / float(b) if float(b) else None
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _filter_output(path: Path, filter_value: str) -> str:
    result = _run([
        "ffmpeg", "-hide_banner", "-i", str(path), "-vf", filter_value,
        "-an", "-f", "null", "-"
    ])
    return result.stderr or ""


def audit_media(path: str | Path, kind: str) -> dict[str, Any]:
    """Check codecs, streams, duration, dimensions, A/V sync, silence and black gaps."""
    file_path = Path(path)
    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {"file": str(file_path), "kind": kind}

    if kind not in {"long", "short"}:
        raise ValueError("kind must be 'long' or 'short'")
    if not file_path.is_file():
        return {"kind": kind, "blocking": True, "file": str(file_path), "passed": False,
                "errors": ["ملف الفيديو غير موجود"], "warnings": [], "metrics": metrics}

    size = file_path.stat().st_size
    metrics["fileSizeBytes"] = size
    if size < 100_000:
        errors.append("حجم ملف الفيديو صغير بشكل غير معتاد")

    probe = _run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,duration,r_frame_rate,sample_rate,channels",
        "-of", "json", str(file_path)
    ])
    if probe.returncode != 0:
        return {"kind": kind, "blocking": True, "file": str(file_path), "passed": False,
                "errors": ["تعذّر فحص الملف بواسطة ffprobe: " + probe.stderr[-500:]],
                "warnings": warnings, "metrics": metrics}

    try:
        meta = json.loads(probe.stdout)
    except json.JSONDecodeError:
        return {"kind": kind, "blocking": True, "file": str(file_path), "passed": False,
                "errors": ["استجابة ffprobe ليست JSON صالحًا"], "warnings": warnings, "metrics": metrics}

    streams = meta.get("streams") or []
    video = next((x for x in streams if x.get("codec_type") == "video"), None)
    audio = next((x for x in streams if x.get("codec_type") == "audio"), None)
    duration = _parse_seconds((meta.get("format") or {}).get("duration"))
    video_duration = _parse_seconds((video or {}).get("duration"))
    audio_duration = _parse_seconds((audio or {}).get("duration"))
    metrics.update({
        "durationSeconds": duration,
        "videoCodec": (video or {}).get("codec_name"),
        "audioCodec": (audio or {}).get("codec_name"),
        "width": (video or {}).get("width"),
        "height": (video or {}).get("height"),
        "fps": _parse_rate((video or {}).get("r_frame_rate")),
        "sampleRate": int((audio or {}).get("sample_rate") or 0) if audio else None,
        "channels": (audio or {}).get("channels") if audio else None,
    })
    if not video:
        errors.append("مسار الصورة غير موجود")
    if not audio:
        errors.append("مسار الصوت غير موجود")
    if duration is None or duration <= 0:
        errors.append("مدة الملف غير صالحة")
    else:
        low, high = (25, 35) if kind == "short" else (45, 420)
        if not low <= duration <= high:
            errors.append(f"مدة {kind} يجب أن تكون بين {low} و{high} ثانية؛ الحالية {duration:.1f}")
        elif kind == "short" and duration > 60:
            warnings.append(f"الشورت أطول من دقيقة: {duration:.1f} ثانية")
    if video:
        width, height = int(video.get("width") or 0), int(video.get("height") or 0)
        if kind == "short":
            if width < 720 or height < 1280 or abs((width / max(height, 1)) - (9 / 16)) > 0.015:
                errors.append(f"الشورت يجب أن يكون عموديًا بنسبة 9:16 (720×1280 على الأقل): {width}×{height}")
        elif width < 1280 or height < 720 or width <= height:
            errors.append(f"الفيديو الطويل ليس أفقيًا بالدقة المطلوبة (1280×720 على الأقل): {width}×{height}")
        fps = metrics.get("fps")
        if fps is None or not 20 <= fps <= 60:
            warnings.append(f"معدل الإطارات خارج النطاق المعتاد: {fps}")
    if audio:
        if int(audio.get("sample_rate") or 0) < 32000:
            warnings.append("معدل أخذ عينات الصوت أقل من 32 kHz")
        if video_duration is not None and audio_duration is not None:
            sync_gap = abs(video_duration - audio_duration)
            metrics["audioVideoDurationDifferenceSeconds"] = round(sync_gap, 3)
            if sync_gap > 0.8:
                errors.append(f"فرق مدة الصوت والصورة {sync_gap:.2f} ثانية")
            elif sync_gap > 0.35:
                warnings.append(f"فرق مدة الصوت والصورة {sync_gap:.2f} ثانية")

    if audio:
        silence = _run([
            "ffmpeg", "-hide_banner", "-i", str(file_path),
            "-af", "silencedetect=noise=-38dB:d=2.5", "-vn", "-f", "null", "-"
        ])
        silence_text = silence.stderr or ""
        starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", silence_text)]
        ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", silence_text)]
        silence_durations = []
        for i, start in enumerate(starts):
            end = ends[i] if i < len(ends) else (duration or start)
            silence_durations.append(max(0.0, end - start))
        max_silence = max(silence_durations, default=0.0)
        metrics["longestDetectedSilenceSeconds"] = round(max_silence, 2)
        if max_silence >= 4.0:
            errors.append(f"سكتة صوتية طويلة مكتشفة: {max_silence:.1f} ثانية")
        elif max_silence >= 2.5:
            warnings.append(f"سكتة صوتية تحتاج مراجعة: {max_silence:.1f} ثانية")

        volume = _run([
            "ffmpeg", "-hide_banner", "-i", str(file_path),
            "-af", "volumedetect", "-vn", "-f", "null", "-"
        ])
        volume_text = volume.stderr or ""
        mean = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", volume_text)
        peak = re.search(r"max_volume:\s*(-?[\d.]+)\s*dB", volume_text)
        if mean:
            metrics["meanVolumeDb"] = float(mean.group(1))
            if float(mean.group(1)) < -35:
                warnings.append("متوسط مستوى الصوت منخفض؛ افحص وضوح التعليق")
        if peak:
            metrics["peakVolumeDb"] = float(peak.group(1))
            if float(peak.group(1)) > -0.1:
                warnings.append("قمة الصوت قريبة جدًا من clipping")

    if video:
        black_text = _filter_output(file_path, "blackdetect=d=2.5:pix_th=0.10")
        black_durations = [float(x) for x in re.findall(r"black_duration:\s*([\d.]+)", black_text)]
        max_black = max(black_durations, default=0.0)
        metrics["longestBlackScreenSeconds"] = round(max_black, 2)
        if max_black >= 4.0:
            errors.append(f"شاشة سوداء طويلة مكتشفة: {max_black:.1f} ثانية")
        elif max_black >= 2.5:
            warnings.append(f"مقطع أسود يحتاج مراجعة: {max_black:.1f} ثانية")

    return {
        "kind": kind,
        "blocking": True,
        "file": str(file_path),
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
        "limitations": [
            "تحليل الصمت قد لا يكتشف غياب الكلام إذا كانت الموسيقى تغطيه.",
            "الفحص لا يقيس وضوح النطق أو صحة الترجمة أو تطابق اللقطة مع السرد؛ يلزم الاستماع والمشاهدة.",
        ],
    }


def audit_thumbnail(path: str | Path, vertical: bool = False) -> dict[str, Any]:
    """Basic image dimensions/format/size gate; it does not judge visual appeal."""
    file_path = Path(path)
    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {"file": str(file_path)}
    if not file_path.is_file():
        return {"kind": "thumbnail", "blocking": False, "passed": False, "errors": ["الصورة المصغرة غير موجودة"],
                "warnings": [], "metrics": metrics}
    try:
        from PIL import Image
        with Image.open(file_path) as im:
            width, height = im.size
            metrics.update({"width": width, "height": height, "format": im.format,
                            "fileSizeBytes": file_path.stat().st_size})
            if im.format not in {"JPEG", "PNG"}:
                errors.append("صيغة الصورة يجب أن تكون JPEG أو PNG")
            if width < 640 or height < 360:
                errors.append(f"دقة الصورة منخفضة: {width}×{height}")
            ratio = width / max(height, 1)
            if vertical and not 0.50 <= ratio <= 0.70:
                warnings.append("نسبة صورة الشورت ليست قريبة من 9:16")
            elif not vertical and not 1.65 <= ratio <= 1.82:
                warnings.append("نسبة الصورة ليست قريبة من 16:9؛ تحقق من عرضها على يوتيوب")
            if file_path.stat().st_size > 2_000_000:
                errors.append("حجم الصورة يتجاوز 2 MB")
    except Exception as exc:
        errors.append("تعذّر فتح الصورة: " + str(exc)[:250])
    return {"kind": "thumbnail", "blocking": False, "passed": not errors, "errors": errors,
            "warnings": warnings, "metrics": metrics}


def write_quality_report(results: list[dict[str, Any]], path: str | Path = "quality_report.json") -> None:
    payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "passed": bool(results) and all(x.get("passed") or x.get("blocking") is False for x in results),
        "attentionRequired": any((not x.get("passed")) or bool(x.get("warnings")) for x in results),
        "checks": results,
        "disclaimer": "Automated technical checks only; visual, factual and spoken-content review is still required.",
    }
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
