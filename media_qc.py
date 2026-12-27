"""Hard quality gates for generated Shorts and rendered media."""
import json
import re
import subprocess
from pathlib import Path


def fit_frame_filter(width, height, fps=30, enhance=True):
    """Fit the complete source frame over a blurred, cropped background.

    The foreground uses 'decrease' and is never cropped; only the blurred
    background is enlarged/cropped to fill the canvas.
    """
    if width <= 0 or height <= 0 or fps <= 0:
        raise ValueError("frame dimensions and fps must be positive")
    filters = (
        "split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur=20:2[bgf];"
        f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fgf];"
        "[bgf][fgf]overlay=(W-w)/2:(H-h)/2,setsar=1"
    )
    filters += f",fps={fps}"
    if enhance:
        filters += ",eq=contrast=1.05:saturation=1.12"
    return filters + ",format=yuv420p"


def ass_style_line(name, font_size, primary_color, outline, shadow, alignment, margin_v):
    """Return a valid 15-field ASS style row (without the 'Style: ' prefix)."""
    if int(font_size) <= 0 or int(outline) < 0 or int(shadow) < 0:
        raise ValueError("font size must be positive and outline/shadow non-negative")
    if not 1 <= int(alignment) <= 9 or int(margin_v) < 0:
        raise ValueError("ASS alignment must be 1..9 and margin must be non-negative")
    return (
        f"{name},Noto Naskh Arabic,{int(font_size)},{primary_color},"
        "&H80000000,&H80000000,1,1,"
        f"{int(outline)},{int(shadow)},{int(alignment)},60,60,{int(margin_v)},1"
    )


def validate_short_payload(short, min_words=60, max_words=90):
    scenes = short.get("scenes") if isinstance(short, dict) else None
    if not isinstance(scenes, list) or not 4 <= len(scenes) <= 5:
        raise ValueError("Short must contain 4 to 5 complete scenes")
    if any(not isinstance(s, dict) or not str(s.get("narration", "")).strip()
           or not str(s.get("visual_query_en", "")).strip() for s in scenes):
        raise ValueError("Short contains an incomplete scene")
    words = sum(len(str(s["narration"]).split()) for s in scenes)
    if not min_words <= words <= max_words:
        raise ValueError(f"Short must contain {min_words} to {max_words} words, got {words}")
    first = re.split(r"[.!؟?؛\n]", str(scenes[0]["narration"]).strip(), maxsplit=1)[0].strip()
    if not first or len(first.split()) > 8:
        raise ValueError("Short opening sentence must contain no more than 8 words")
    return words


def validate_media_file(path, runner=subprocess.run, expected_width=None, expected_height=None):
    """Require decodable audio/video and optionally enforce exact output dimensions."""
    if (expected_width is None) != (expected_height is None):
        raise ValueError("expected_width and expected_height must be provided together")
    if expected_width is not None and (expected_width <= 0 or expected_height <= 0):
        raise ValueError("expected video dimensions must be positive")

    target = Path(path)
    probe = runner(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,width,height,sample_rate",
         "-of", "json", str(target)],
        capture_output=True, text=True
    )
    if probe.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {target.name}")
    try:
        data = json.loads(probe.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("ffprobe returned invalid metadata") from exc
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video or not audio:
        raise ValueError(f"{target.name} must contain both video and audio streams")
    if not video.get("width") or not video.get("height"):
        raise ValueError(f"{target.name} has invalid video dimensions")
    width, height = int(video["width"]), int(video["height"])
    if expected_width is not None and (width != expected_width or height != expected_height):
        raise ValueError(
            f"{target.name} must be {expected_width}x{expected_height}, got {width}x{height}"
        )
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0
    if duration <= 0:
        raise ValueError(f"{target.name} has invalid duration")
    decoded = runner(
        ["ffmpeg", "-v", "error", "-xerror", "-i", str(target),
         "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
        capture_output=True, text=True
    )
    if decoded.returncode != 0:
        raise RuntimeError(f"ffmpeg decode check failed for {target.name}")
    return duration

def validate_long_file(path, runner=subprocess.run):
    """Require a rendered long-form video to be exactly 1280x720."""
    return validate_media_file(
        path, runner=runner, expected_width=1280, expected_height=720
    )
