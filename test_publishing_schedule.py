import unittest
from datetime import datetime, timedelta, timezone

from production_schedule import next_publish_at, publication_time, youtube_status


class PublicationScheduleTests(unittest.TestCase):
    def test_regular_slot_is_1753_yemen_time(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        result = next_publish_at(now)
        self.assertEqual(result, datetime(2026, 12, 27, 14, 53, tzinfo=timezone.utc))

    def test_late_manual_run_moves_to_next_day(self):
        now = datetime(2026, 12, 27, 15, 10, tzinfo=timezone.utc)
        result = next_publish_at(now)
        self.assertEqual(result, datetime(2026, 12, 28, 14, 53, tzinfo=timezone.utc))

    def test_short_is_at_least_48_hours_after_long(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        long_status = youtube_status(now=now)
        long_go_live = publication_time(long_status, now)
        short_status = youtube_status(now=now, not_before=long_go_live + timedelta(hours=48))
        short_go_live = publication_time(short_status, now)
        self.assertGreaterEqual(short_go_live - long_go_live, timedelta(hours=48))

    def test_non_public_upload_keeps_requested_privacy(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        status = youtube_status(now=now, privacy="private")
        self.assertEqual(status["privacyStatus"], "private")
        self.assertNotIn("publishAt", status)


if __name__ == "__main__":
    unittest.main()
