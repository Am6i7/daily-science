import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from publication_state import (
    completed_for_day,
    get_day_state,
    local_day_key,
    pending_short_video_id,
    record_upload,
)


class PublicationStateTests(unittest.TestCase):
    def test_day_key_uses_yemen_local_date(self):
        now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)
        self.assertEqual(local_day_key(now), "2026-12-29")

    def test_long_upload_is_recorded_but_short_remains_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "publication_state.json"
            now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)
            entry = record_upload("long", "long1234567", now, path)
            self.assertEqual(entry["long_video_id"], "long1234567")
            self.assertIsNone(entry.get("short_video_id"))
            self.assertFalse(completed_for_day(entry))
            self.assertEqual(pending_short_video_id(entry), "long1234567")
            self.assertEqual(get_day_state(now, path)["long_video_id"], "long1234567")

    def test_recording_short_completes_day(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "publication_state.json"
            now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)
            record_upload("long", "long1234567", now, path)
            entry = record_upload("short", "short123456", now, path)
            self.assertTrue(completed_for_day(entry))
            self.assertIsNone(pending_short_video_id(entry))
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["2026-12-29"]["short_video_id"], "short123456")

    def test_old_day_does_not_satisfy_today_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "publication_state.json"
            yesterday = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)
            today = datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc)
            record_upload("long", "oldlong12345", yesterday, path)
            record_upload("short", "oldshort1234", yesterday, path)
            self.assertEqual(get_day_state(today, path), {})

    def test_invalid_upload_kind_or_empty_video_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "publication_state.json"
            with self.assertRaises(ValueError):
                record_upload("thumbnail", "video1234567", path=path)
            with self.assertRaises(ValueError):
                record_upload("long", "", path=path)

    def test_naive_datetime_is_treated_as_utc(self):
        now = datetime(2026, 12, 28, 21, 30)
        self.assertEqual(local_day_key(now), "2026-12-29")


if __name__ == "__main__":
    unittest.main()
