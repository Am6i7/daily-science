# Daily Science — YouTube comment replies

The comment manager reads recent published comments on the channel, uses the existing
Gemini router to draft a short answer grounded in the video's title and description,
then appends one like-and-subscribe invitation in the same language. It does not
publish top-level comments.

## Safety defaults

- Publishing is OFF by default. The job runs in dry-run mode until the repository
  Actions variable COMMENTS_AUTO_REPLY is explicitly set to true.
- A manual workflow run starts with dry_run=true; it cannot publish in that mode.
- At most 8 replies are published per run. The scheduled workflow runs every 6 hours.
- Only published video comments are considered. The default lookback is 30 days.
- Spam, insults, personal-data requests, health/diagnosis requests, and cases needing
  fact-checking are skipped or marked for human review.
- The state cache stores SHA-256 digests of comment IDs only. It does not store comment
  text, channel-user names, or user-channel IDs.
- A reply already visible from the channel owner is detected where possible, in addition
  to the deduplication cache.

## Required GitHub Actions secrets

The workflow uses the existing secrets if available:

- GEMINIAPIKEY
- YTREFRESH_EDIT, YTCLIENTID_EDIT, YTCLIENTSECRET_EDIT, or the base
  YTREFRESH, YTCLIENTID, YTCLIENTSECRET.

For the cleanest setup, create a dedicated refresh token and save it as
YTREFRESH_COMMENTS. Optionally provide matching
YTCLIENTID_COMMENTS and YTCLIENTSECRET_COMMENTS; otherwise the script uses
the matching _EDIT OAuth client, then the base client.

## OAuth permission

YouTube's comments.insert endpoint requires this exact scope:

https://www.googleapis.com/auth/youtube.force-ssl

An upload-only or read-only refresh token is not enough to publish replies. The script
will stop and report the required scope if YouTube rejects a write for insufficient
permissions.

IMPORTANT SECURITY NOTE: youtube.force-ssl is broader than comment replies. Google
documents that it can see, edit, and permanently delete YouTube videos, ratings,
comments, and captions. The code added here only calls the comment-reading and
comment-reply methods, but anyone who obtains the refresh token may have the broader
scope granted to that app. Keep it only in GitHub Actions Secrets and never put it in
the repository, workflow logs, or chat.

For an External OAuth app in Testing status, Google limits the test-user list and
authorizations (including offline refresh tokens) expire after 7 days. For an
automation intended to keep running, inspect Google Auth Platform → Audience and
Publishing status. Moving the app to Production avoids the Testing seven-day expiry,
but Google may require the app verification steps that apply to the scope and project.
The Cloud Console itself must be checked by the project owner; this repository cannot
read that private project configuration.

To create a dedicated refresh token, use a Desktop app OAuth client belonging to
the same Google Cloud project where the YouTube Data API v3 is enabled. On a trusted
local computer with Python and this repository available, set the matching OAuth client
environment variables and run python authorize_comments.py. Complete Google's consent
screen for the channel owner account, then copy the printed refresh token directly into
GitHub → Settings → Secrets and variables → Actions as YTREFRESH_COMMENTS.
Never paste the token into chat, an issue, a commit, or a public log. Do not run the
authorization helper in GitHub Actions.

## Enablement steps

1. In repository Settings → Secrets and variables → Actions, verify GEMINIAPIKEY
   and a matching YouTube refresh-token/client-ID/client-secret set.
2. Leave the repository Actions variable COMMENTS_AUTO_REPLY unset or set it to
   false initially.
3. Open Actions → YouTube comment replies → Run workflow and leave
   dry_run=true. Check the run summary for scan/draft/review counts. No replies
   are published in this mode.
4. After confirming the OAuth token has the youtube.force-ssl scope, set the
   Actions variable COMMENTS_AUTO_REPLY to true. Scheduled runs can then publish
   replies. A manual run still requires dry_run=false to publish.

## How responses are written

The generated answer is limited to 2–3 sentences and follows the commenter's language.
The code appends one of several brief calls to like the video and subscribe to
Daily Science. It does not invent facts when the video's description lacks context;
uncertain, sensitive, or high-risk comments are sent to manual review.

The manager uses YouTube Data API v3:
- commentThreads.list to collect published channel video comment threads.
- comments.list when needed to check whether the channel already replied.
- comments.insert with the top-level comment ID as snippet.parentId to publish a reply.
