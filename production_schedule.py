"""Deterministic YouTube publication slots and minimum spacing rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

PUBLISH_UTC_HOUR = 14
PUBLISH_UTC_MINUTE = 53
MIN_SCHEDULE_LEAD = timedelta(minutes=30)


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def next_publish_at(
    now: datetime | None = None,
    not_before: datetime | None = None,
) -> datetime:
    """Return the next daily 17:53 Yemen-time slot, respecting not_before."""
    current = _utc(now)
    earliest = _utc(not_before) if not_before is not None else None
    slot = current.replace(
        hour=PUBLISH_UTC_HOUR,
        minute=PUBLISH_UTC_MINUTE,
        second=0,
        microsecond=0,
    )
    if slot <= current + MIN_SCHEDULE_LEAD:
        slot += timedelta(days=1)
    while earliest is not None and slot < earliest:
        slot += timedelta(days=1)
    return slot


def youtube_status(
    now: datetime | None = None,
    privacy: str = "public",
    not_before: datetime | None = None,
) -> dict[str, object]:
    """Create a YouTube API status object; public videos are always scheduled."""
    current = _utc(now)
    status: dict[str, object] = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
    }
    if privacy == "public":
        publish_at = next_publish_at(current, not_before)
        status.update(
            privacyStatus="private",
            publishAt=publish_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    return status


def publication_time(
    status: dict[str, object],
    now: datetime | None = None,
) -> datetime:
    """Return the planned go-live instant or the current instant for unscheduled uploads."""
    raw = status.get("publishAt")
    if isinstance(raw, str) and raw:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    return _utc(now)
