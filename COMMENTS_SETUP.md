# Daily Science — YouTube comment replies

The comment manager uses Gemini to draft a concise answer based on the video title,
description, and (for a viewer reply) the original top-level comment. It appends one
brief like-and-subscribe invitation in the same language.

## What it handles

- Published comments on the channel's videos, including top-level comments and
  one-level viewer replies returned by the YouTube Data API.
- It checks the author of each individual comment. Comments written by the channel
  itself are ignored. If the author channel ID is unavailable, the comment is held
  from automatic replying and counted for review.
- A previous channel reply to the same thread does not block a response to a
  different, newer viewer comment in that thread. Every comment ID is independently
  deduplicated.
- For a viewer reply, YouTube's API only supports one reply level. The bot therefore
  attaches its response to the thread's top-level comment, not directly to the
  viewer's reply.
- A new comment on an older video can still be considered: the 30-day lookback is
  based on the comment's publication date, not the video's upload date.
- The manager scans up to 1,000 newest video comment threads and up to 1,000
  individual comments (top-level plus replies) per run. It evaluates up to 8 comments
  per run by default; the schedule checks every six hours.
- Only published video comments are scanned. Community posts and comments held for
  review are not covered by this workflow/API path.
- Because scanning and replies are bounded, this is not a guarantee to reply to
  literally every comment on a very high-volume channel. Newer threads are scanned
  first; activity outside the scan limits may be delayed or missed, especially a
  new reply under a very old thread outside the newest 1,000 threads.

## Safety defaults

- Publishing is OFF by default. Scheduled runs are skipped until the repository
  Actions variable COMMENTS_AUTO_REPLY is explicitly set to true.
- A manual workflow run defaults to dry_run=true, so it cannot publish replies
  unless the operator explicitly selects dry_run=false and the variable is true.
- The manual workflow defaults to a one-reply limit; scheduled runs allow at most
  eight replies per run.
- Spam, insults, personal-data requests, health/diagnosis requests, and cases needing
  scientific fact-checking are skipped or sent to review.
- Each comment ID is stored only as a SHA-256 digest in the state cache. Comment text,
  user names, and channel IDs are not persisted by the manager.
- The state cache is used to avoid duplicate responses across runs.

## Required GitHub Actions secrets

- GEMINIAPIKEY
- YTREFRESH_COMMENTS
- YTCLIENTID_COMMENTS
- YTCLIENTSECRET_COMMENTS

When using the dedicated comments refresh token, its Client ID and Client Secret must
belong to the same OAuth client that was used to create that token. Existing _EDIT
or base credentials remain fallback options in the code, but the dedicated three
secrets are recommended to avoid mixing tokens and OAuth clients.

## OAuth permission

YouTube's comments.insert endpoint requires:

https://www.googleapis.com/auth/youtube.force-ssl

This permission is broader than comment replies. Google documents that it can see,
edit, and permanently delete YouTube videos, ratings, comments, and captions. The
code in this repository uses it for comment reading and replying only. Keep the
refresh token and Client Secret exclusively in GitHub Actions Secrets; never commit
or paste them into chat or logs.

For an External OAuth app in Testing status, offline refresh-token authorizations
expire after 7 days. Check Google Auth Platform → Audience and Publishing status.
Production status avoids the Testing seven-day expiry, but Google may require
verification steps depending on the app and requested scopes.

## Enablement and tests

1. In repository Settings → Secrets and variables → Actions, add the four secrets
   listed above. The OAuth refresh token, Client ID and Client Secret must match.
2. Leave COMMENTS_AUTO_REPLY unset or set it to false initially.
3. Use the separate Check YouTube comment authorization workflow to verify
   token refresh, the granted scope, the channel identity, and read-only comment
   access. This workflow does not publish, edit, or delete comments.
4. Open YouTube comment replies → Run workflow with dry_run=true and
   max_replies=1 to preview one decision without publishing.
5. After the OAuth/read-only check and preview both succeed, set
   COMMENTS_AUTO_REPLY=true. For the first live test, run manually with
   dry_run=false and max_replies=1.
6. Scheduled runs then check every six hours. Review the GitHub Actions summary
   and YouTube Studio comments after the first live test.

## How responses are written

The answer follows the commenter's language, is limited to a few concise sentences,
and is grounded in the video's title/description and the original thread context.
Cited pages from the video description (a Short uses its long video's) are read
as references, a second pass searches PubMed (NIH), the NASA library and Wikipedia and must
approve every reply before it is posted (a factual reply must cite that evidence),
and about one reply in four gets one of several short invitations to like the video and subscribe
to Daily Science. Uncertain scientific claims and sensitive requests go to review.

## YouTube Data API methods

- commentThreads.list retrieves published channel video comment threads.
- comments.list retrieves all replies for threads where the embedded reply list
  is incomplete.
- comments.insert publishes the generated response using the top-level comment
  ID as snippet.parentId.

## Schedule and question comments

- The workflow runs every 15 minutes (GitHub may delay scheduled runs).
- question_poster.py posts one question on each video that became public in the last 72 hours. Pinning is manual; the public API cannot pin.
- Reply drafts are capped at 12 per UTC day to protect the Gemini quota used by video production.
- Set COMMENTS_AUTO_REPLY=false to stop both questions and replies.
