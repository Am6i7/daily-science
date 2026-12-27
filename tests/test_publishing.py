import unittest

from publishing import publish_pair


class PublishPairTests(unittest.TestCase):
    def test_releases_both_videos_with_same_target_status(self):
        calls = []
        def update(video_id, status):
            calls.append((video_id, status))
        result = publish_pair(update, "long-id", "short-id", {"privacyStatus": "private", "publishAt": "2030-01-01T12:00:00Z"})
        self.assertEqual(result, ["long-id", "short-id"])
        self.assertEqual([item[0] for item in calls], ["long-id", "short-id"])

    def test_rolls_both_back_to_private_when_second_update_fails(self):
        calls = []
        def update(video_id, status):
            calls.append((video_id, status))
            if video_id == "short-id" and status.get("publishAt"):
                raise RuntimeError("simulated update failure")
        with self.assertRaisesRegex(RuntimeError, "simulated update failure"):
            publish_pair(update, "long-id", "short-id", {"privacyStatus": "private", "publishAt": "2030-01-01T12:00:00Z"})
        self.assertIn(("long-id", {"privacyStatus": "private"}), calls)
        self.assertIn(("short-id", {"privacyStatus": "private"}), calls)


    def test_reports_rollback_failure_instead_of_claiming_both_are_private(self):
        def update(video_id, status):
            if video_id == "short-id" and status.get("publishAt"):
                raise RuntimeError("simulated schedule failure")
            if video_id == "long-id" and not status.get("publishAt"):
                raise PermissionError("simulated rollback permission failure")

        with self.assertRaisesRegex(RuntimeError, "rollback attempts failed.*long-id: PermissionError"):
            publish_pair(
                update, "long-id", "short-id",
                {"privacyStatus": "private", "publishAt": "2030-01-01T12:00:00Z"}
            )


if __name__ == "__main__":
    unittest.main()
