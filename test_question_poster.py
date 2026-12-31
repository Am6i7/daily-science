import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from question_poster import clean_question, post_questions

NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


def video(video_id, published, privacy="public"):
    return {"id": video_id, "status": {"privacyStatus": privacy},
            "snippet": {"title": "t", "description": "d", "publishedAt": published}}


def fake_youtube(videos, comments=()):
    yt = MagicMock()
    yt.channels().list().execute.return_value = {"items": [
        {"id": "me", "contentDetails": {"relatedPlaylists": {"uploads": "u"}}}]}
    yt.playlistItems().list().execute.return_value = {
        "items": [{"contentDetails": {"videoId": v["id"]}} for v in videos]}
    yt.videos().list().execute.return_value = {"items": videos}
    yt.commentThreads().list().execute.return_value = {"items": [
        {"snippet": {"topLevelComment": {"snippet": {"authorChannelId": {"value": c}}}}} for c in comments]}
    yt.commentThreads().insert.reset_mock()
    return yt


class QuestionPosterTests(unittest.TestCase):
    def test_posts_once_and_only_on_recent_public(self):
        yt = fake_youtube([video("new", "2026-12-31T09:00:00Z"),
                           video("old", "2026-12-01T09:00:00Z"),
                           video("hidden", "2026-12-31T09:00:00Z", "private")])
        state = {}
        self.assertEqual(post_questions(yt, state, None, False, NOW), (1, 0))
        self.assertEqual(post_questions(yt, state, None, False, NOW), (0, 0))
        self.assertEqual(yt.commentThreads().insert.call_count, 1)

    def test_skips_video_with_existing_channel_comment(self):
        yt = fake_youtube([video("new", "2026-12-31T09:00:00Z")], comments=["me"])
        self.assertEqual(post_questions(yt, {}, None, False, NOW), (0, 0))
        yt.commentThreads().insert.assert_not_called()

    def test_dry_run_publishes_nothing(self):
        yt = fake_youtube([video("new", "2026-12-31T09:00:00Z")])
        post_questions(yt, {}, None, True, NOW)
        yt.commentThreads().insert.assert_not_called()

    def test_rejects_unsafe_model_output(self):
        self.assertEqual(clean_question("زوروا http://x.com الآن؟"), "")
        self.assertEqual(clean_question(""), "")
        self.assertTrue(clean_question("ما رأيك في هذا الأمر؟").endswith("👇"))


if __name__ == "__main__":
    unittest.main()
