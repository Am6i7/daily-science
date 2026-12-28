"""Persistent per-Yemen-day publication state for long videos and Shorts."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

YEMEN = ZoneInfo("Asia/Aden")
STATE_PATH = Path("publication_state.json")


def _utc(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        return current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def local_day_key(value: datetime | None = None) -> str:
    """Calendar date in Yemen, including correct timezone handling."""
    return _utc(value).astimezone(YEMEN).date().isoformat()


def load_state(path: str | Path = STATE_PATH) -> dict[str, Any]:
    state_path = Path(path)
    if not state_path.exists():
        return {}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("publication state must be a JSON object")
    return data


def get_day_state(
    value: datetime | None = None,
    path: str | Path = STATE_PATH,
) -> dict[str, Any]:
    """Return this Yemen calendar day's record without mutating the file."""
    state = load_state(path)
    entry = state.get(local_day_key(value), {})
    return dict(entry) if isinstance(entry, dict) else {}


def record_upload(
    kind: str,
    video_id: str,
    published_at: datetime | None = None,
    path: str | Path = STATE_PATH,
) -> dict[str, Any]:
    """Record a confirmed long or Short upload under its planned Yemen publish day."""
    if kind not in {"long", "short"}:
        raise ValueError("kind must be 'long' or 'short'")
    video_id = str(video_id or "").strip()
    if not video_id:
        raise ValueError("video_id is required")

    state = load_state(path)
    day = local_day_key(published_at)
    entry = state.setdefault(day, {})
    if not isinstance(entry, dict):
        entry = {}
        state[day] = entry

    key = "long_video_id" if kind == "long" else "short_video_id"
    entry[key] = video_id
    entry["updated_at_utc"] = datetime.now(timezone.utc).isoformat()

    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_suffix(state_path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, state_path)
    return dict(entry)


def completed_for_day(entry: dict[str, Any]) -> bool:
    """True only when both a long video and a Short have confirmed YouTube IDs."""
    return bool(entry.get("long_video_id") and entry.get("short_video_id"))


def pending_short_video_id(entry: dict[str, Any]) -> str | None:
    """Return the already-uploaded long ID if today's Short still needs recovery."""
    long_id = str(entry.get("long_video_id") or "").strip()
    short_id = str(entry.get("short_video_id") or "").strip()
    return long_id if long_id and not short_id else None
