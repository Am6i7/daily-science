"""Read-only check for the Daily Science YouTube comment OAuth credentials.

This script refreshes the OAuth token, verifies the granted scope, resolves the
authenticated channel, and requests at most one published comment thread.
It NEVER inserts, edits, or deletes comments.
"""
from __future__ import annotations

import os
import sys

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

REQUIRED_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
TOKEN_URI = "https://oauth2.googleapis.com/token"


def required_env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise RuntimeError("Missing environment variable: " + " or ".join(names))


def main() -> int:
    try:
        refresh_token = required_env("YTREFRESH_COMMENTS")
        client_id = required_env("YTCLIENTID_COMMENTS", "YTCLIENTID_EDIT", "YTCLIENTID")
        client_secret = required_env(
            "YTCLIENTSECRET_COMMENTS", "YTCLIENTSECRET_EDIT", "YTCLIENTSECRET"
        )

        credentials = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=TOKEN_URI,
            client_id=client_id,
            client_secret=client_secret,
        )

        print("[1/4] Refreshing OAuth access token...")
        credentials.refresh(Request())
        print("PASS: Google accepted the refresh token.")

        print("[2/4] Checking granted OAuth scopes...")
        token_info = requests.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"access_token": credentials.token},
            timeout=20,
        )
        token_info.raise_for_status()
        scopes = set(str(token_info.json().get("scope", "")).split())
        if REQUIRED_SCOPE not in scopes:
            print("FAIL: The token does not contain youtube.force-ssl.")
            print("Create a new refresh token and authorize the exact scope:")
            print(REQUIRED_SCOPE)
            return 2
        print("PASS: youtube.force-ssl is present.")

        print("[3/4] Checking the authenticated YouTube channel...")
        youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
        channel_response = youtube.channels().list(
            part="id,snippet", mine=True, maxResults=1
        ).execute()
        channels = channel_response.get("items", [])
        if not channels:
            print("FAIL: Google authentication succeeded, but no channel was returned.")
            print("Check that the OAuth consent was granted by the Google account that owns Daily Science.")
            return 3

        channel = channels[0]
        channel_id = channel.get("id")
        channel_title = channel.get("snippet", {}).get("title", "(title unavailable)")
        print("PASS: Authenticated YouTube channel found: " + channel_title)

        print("[4/4] Checking read access to published comment threads...")
        response = youtube.commentThreads().list(
            part="snippet",
            allThreadsRelatedToChannelId=channel_id,
            moderationStatus="published",
            maxResults=1,
            textFormat="plainText",
        ).execute()
        count = len(response.get("items", []))
        print(f"PASS: YouTube returned the comment-thread request successfully ({count} thread(s) in this sample).")
        print("")
        print("READ-ONLY CHECK PASSED.")
        print("No comments were published, edited, or deleted.")
        print("The OAuth scope is present, but this read-only check does not perform a live reply.")
        return 0

    except HttpError as error:
        status = getattr(getattr(error, "resp", None), "status", "unknown")
        print(f"FAIL: YouTube Data API returned HTTP {status}.")
        print("Check the selected Google account, YouTube Data API enablement, and project/client pairing.")
        return 4
    except requests.HTTPError as error:
        status = getattr(error.response, "status_code", "unknown")
        print(f"FAIL: Google token inspection returned HTTP {status}.")
        print("Check the OAuth client ID/secret and refresh token pairing.")
        return 5
    except Exception as error:
        # Do not print exception payloads that might contain credential material.
        print(f"FAIL: {type(error).__name__}: {str(error)[:220]}")
        print("No comment write operation was attempted.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
