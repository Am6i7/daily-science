import unittest
from datetime import datetime, timedelta, timezone

from production_schedule import next_publish_at, publication_time, youtube_status


class PublicationScheduleTests(unittest.TestCase):
    def test_regular_long_slot_is_1753_yemen_time(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        result = next_publish_at(now, slot="long")
        self.assertEqual(result, datetime(2026, 12, 27, 14, 53, tzinfo=timezone.utc))

    def test_short_slot_is_2053_yemen_time(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        result = next_publish_at(now, slot="short")
        self.assertEqual(result, datetime(2026, 12, 27, 17, 53, tzinfo=timezone.utc))

    def test_late_manual_run_moves_to_next_day(self):
        now = datetime(2026, 12, 27, 15, 10, tzinfo=timezone.utc)
        result = next_publish_at(now, slot="long")
        self.assertEqual(result, datetime(2026, 12, 28, 14, 53, tzinfo=timezone.utc))

    def test_short_is_scheduled_three_hours_after_long(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        long_status = youtube_status(now=now, slot="long")
        long_go_live = publication_time(long_status, now)
        short_status = youtube_status(
            now=now,
            not_before=long_go_live + timedelta(hours=3),
            slot="short",
        )
        short_go_live = publication_time(short_status, now)
        self.assertEqual(short_go_live - long_go_live, timedelta(hours=3))
        self.assertEqual(short_go_live.date(), long_go_live.date())

    def test_short_slot_respects_not_before_and_lead_time(self):
        now = datetime(2026, 12, 27, 17, 30, tzinfo=timezone.utc)
        earliest = datetime(2026, 12, 27, 17, 40, tzinfo=timezone.utc)
        result = next_publish_at(now, not_before=earliest, slot="short")
        self.assertEqual(result, datetime(2026, 12, 28, 17, 53, tzinfo=timezone.utc))

    def test_non_public_upload_keeps_requested_privacy(self):
        now = datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc)
        status = youtube_status(now=now, privacy="private")
        self.assertEqual(status["privacyStatus"], "private")
        self.assertNotIn("publishAt", status)

    def test_invalid_slot_is_rejected(self):
        with self.assertRaises(ValueError):
            next_publish_at(datetime(2026, 12, 27, 8, 17, tzinfo=timezone.utc), slot="middle")


if __name__ == "__main__":
    unittest.main()
