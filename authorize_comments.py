"""Generate a YouTube refresh token with the comment-reply scope.

Run locally only. Never run this in GitHub Actions or commit the printed token.
"""
import os
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"


def main() -> None:
    client_id = (
        os.environ.get("YTCLIENTID_COMMENTS")
        or os.environ.get("YTCLIENTID_EDIT")
        or os.environ.get("YTCLIENTID")
    )
    client_secret = (
        os.environ.get("YTCLIENTSECRET_COMMENTS")
        or os.environ.get("YTCLIENTSECRET_EDIT")
        or os.environ.get("YTCLIENTSECRET")
    )
    if not client_id or not client_secret:
        raise SystemExit(
            "Set YTCLIENTID_COMMENTS/YTCLIENTSECRET_COMMENTS or the matching "
            "YTCLIENTID_EDIT/YTCLIENTSECRET_EDIT environment variables."
        )

    config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    flow = InstalledAppFlow.from_client_config(config, scopes=[SCOPE])
    credentials = flow.run_local_server(
        host="localhost",
        port=8765,
        open_browser=False,
        access_type="offline",
        prompt="consent",
    )
    if not credentials.refresh_token:
        raise SystemExit(
            "Google did not return a refresh token. Revoke the old app grant in your Google Account "
            "and run this tool again with prompt=consent."
        )
    print("\nAdd this value as the GitHub Actions secret YTREFRESH_COMMENTS:")
    print(credentials.refresh_token)
    print("\nDo not share it in chat or commit it to the repository.")


if __name__ == "__main__":
    main()
