"""Release every already-scheduled private upload on the authenticated channel now.

This updates existing YouTube video resources; it does not upload or duplicate media.
"""
import os
from datetime import datetime, timezone

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def utc_now():
    return datetime.now(timezone.utc)


def parse_utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def main():
    required = ("YTCLIENTID_EDIT", "YTCLIENTSECRET_EDIT", "YTREFRESH_EDIT")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise SystemExit("Missing GitHub Actions secrets: " + ", ".join(missing))

    creds = Credentials(
        None,
        refresh_token=os.environ["YTREFRESH_EDIT"],
        client_id=os.environ["YTCLIENTID_EDIT"],
        client_secret=os.environ["YTCLIENTSECRET_EDIT"],
        token_uri="https://oauth2.googleapis.com/token",
    )
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    channels = youtube.channels().list(
        part="id,snippet,contentDetails", mine=True
    ).execute().get("items", [])
    if len(channels) != 1:
        raise SystemExit(
            f"Expected exactly one owner-authorized channel; found {len(channels)}."
        )

    channel = channels[0]
    channel_id = channel["id"]
    channel_title = channel.get("snippet", {}).get("title", channel_id)
    uploads_playlist = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    print(f"Authorized channel: {channel_title} ({channel_id})")

    video_ids = []
    page_token = None
    while True:
        page = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_playlist,
            maxResults=50,
            pageToken=page_token,
        ).execute()
        video_ids.extend(
            item["contentDetails"]["videoId"]
            for item in page.get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        )
        page_token = page.get("nextPageToken")
        if not page_token:
            break

    scheduled = []
    for start in range(0, len(video_ids), 50):
        batch = video_ids[start:start + 50]
        response = youtube.videos().list(
            part="id,snippet,status",
            id=",".join(batch),
            maxResults=50,
        ).execute()
        for video in response.get("items", []):
            if video.get("snippet", {}).get("channelId") != channel_id:
                continue
            status = video.get("status", {})
            publish_at = status.get("publishAt")
            if (
                status.get("privacyStatus") == "private"
                and publish_at
                and parse_utc(publish_at) > utc_now()
            ):
                scheduled.append(video)

    if not scheduled:
        print("No future-scheduled private uploads were found. Nothing was changed.")
        return

    print(f"Found {len(scheduled)} scheduled video(s). Releasing existing uploads now.")
    updated = 0
    failures = 0
    writable_status_fields = (
        "license",
        "embeddable",
        "publicStatsViewable",
        "selfDeclaredMadeForKids",
        "containsSyntheticMedia",
    )

    for video in scheduled:
        video_id = video["id"]
        title = video.get("snippet", {}).get("title", "(untitled)")
        original_status = video.get("status", {})
        status = {
            key: original_status[key]
            for key in writable_status_fields
            if key in original_status
        }
        status["privacyStatus"] = "public"
        # Omitting publishAt clears the future schedule so it can go public immediately.
        try:
            result = youtube.videos().update(
                part="status",
                body={"id": video_id, "status": status},
            ).execute()
            final_status = result.get("status", {}).get("privacyStatus")
            if final_status != "public":
                failures += 1
                print(f"NOT CONFIRMED: {video_id} | {title} | returned={final_status}")
            else:
                updated += 1
                print(f"NOW PUBLIC: https://youtu.be/{video_id} | {title}")
        except Exception as exc:
            failures += 1
            print(f"FAILED: {video_id} | {title} | {type(exc).__name__}: {str(exc)[:500]}")

    print(f"RESULT: {updated} public, {failures} not confirmed, {len(scheduled)} scheduled found.")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
