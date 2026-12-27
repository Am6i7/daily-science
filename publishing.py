"""Best-effort paired release helper; YouTube updates are not an atomic transaction."""


def publish_pair(update_status, long_video_id, short_video_id, target_status):
    """Apply the same release status to both videos; roll both back to private on failure."""
    if not long_video_id or not short_video_id or long_video_id == short_video_id:
        raise ValueError("A distinct long video ID and Short video ID are required")
    released = []
    try:
        update_status(long_video_id, dict(target_status))
        released.append(long_video_id)
        update_status(short_video_id, dict(target_status))
        released.append(short_video_id)
        return released
    except Exception:
        rollback_errors = []
        for video_id in (long_video_id, short_video_id):
            try:
                update_status(video_id, {"privacyStatus": "private"})
            except Exception as rollback_error:
                rollback_errors.append(f"{video_id}: {type(rollback_error).__name__}")
        if rollback_errors:
            raise RuntimeError(
                "Pair release failed and one or more rollback attempts failed: " + ", ".join(rollback_errors)
            )
        raise
