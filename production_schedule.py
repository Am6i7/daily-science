"""Deterministic YouTube publication slots for long videos and daily Shorts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

# 17:53 Yemen time (UTC+3) for long videos.
PUBLISH_UTC_HOUR = 14
PUBLISH_UTC_MINUTE = 53

# 20:53 Yemen time (UTC+3), three hours after the long-video slot.
# This allows one long video and one Short to publish every day.
SHORT_PUBLISH_UTC_HOUR = 17
SHORT_PUBLISH_UTC_MINUTE = 53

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
    slot: str = "long",
) -> datetime:
    """Return the next future long/Short slot, respecting the requested earliest time."""
    if slot == "long":
        hour, minute = PUBLISH_UTC_HOUR, PUBLISH_UTC_MINUTE
    elif slot == "short":
        hour, minute = SHORT_PUBLISH_UTC_HOUR, SHORT_PUBLISH_UTC_MINUTE
    else:
        raise ValueError("slot must be 'long' or 'short'")

    current = _utc(now)
    earliest = _utc(not_before) if not_before is not None else None
    publish_at = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if publish_at <= current + MIN_SCHEDULE_LEAD:
        publish_at += timedelta(days=1)
    while earliest is not None and publish_at < earliest:
        publish_at += timedelta(days=1)
    return publish_at


def youtube_status(
    now: datetime | None = None,
    privacy: str = "public",
    not_before: datetime | None = None,
    slot: str = "long",
) -> dict[str, object]:
    """Create a YouTube API status object; public uploads are scheduled."""
    current = _utc(now)
    status: dict[str, object] = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
    }
    if privacy == "public":
        publish_at = next_publish_at(current, not_before, slot=slot)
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
