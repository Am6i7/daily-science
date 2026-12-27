import json
import tempfile
import unittest
from pathlib import Path

from media_quality import audit_media, audit_script, write_quality_report


def valid_payload():
    long_line = " ".join(["معلومة"] * 34)
    short_line = " ".join(["حقيقة"] * 15)
    return {
        "topic": "موضوع علمي",
        "title": "لماذا يحدث هذا في الفضاء؟",
        "description": "شرح علمي مبسط للظاهرة.",
        "sources": ["NASA — nasa.gov", "ESA — esa.int"],
        "tags": ["فضاء", "علم", "فيزياء", "كواكب", "نجوم", "علوم", "معلومة", "حقائق"],
        "thumb_text": "سر الفضاء",
        "scenes": [
            {"narration": long_line, "visual_query_en": "space stars", "chapter": "البداية"}
            for _ in range(9)
        ],
        "short": {
            "title": "حقيقة مدهشة عن الفضاء",
            "description": "معلومة علمية سريعة.",
            "hook_text": "سر مخفي",
            "scenes": [
                {"narration": short_line, "visual_query_en": "space stars"}
                for _ in range(4)
            ],
        },
    }


class ScriptQualityTests(unittest.TestCase):
    def test_valid_script_passes_constraints(self):
        result = audit_script(valid_payload())
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["metrics"]["longWordCount"], 306)
        self.assertEqual(result["metrics"]["shortWordCount"], 60)

    def test_short_with_wrong_word_count_is_blocked(self):
        payload = valid_payload()
        payload["short"]["scenes"] = payload["short"]["scenes"][:2]
        result = audit_script(payload)
        self.assertFalse(result["passed"])
        self.assertTrue(any("55–70" in item or "4 مشاهد" in item for item in result["errors"]))

    def test_missing_scientific_sources_is_blocked(self):
        payload = valid_payload()
        payload["sources"] = []
        result = audit_script(payload)
        self.assertFalse(result["passed"])
        self.assertTrue(any("مصدرين" in item for item in result["errors"]))

    def test_short_narration_is_repairable_not_blocking(self):
        # the 2026-12-27 run produced 243 words: it must be repaired, not lose the day
        payload = valid_payload()
        for scene in payload["scenes"]:
            scene["narration"] = " ".join(["معلومة"] * 27)
        result = audit_script(payload)
        self.assertTrue(result["passed"], result["errors"])
        self.assertTrue(result["fixable"])

    def test_truncated_script_is_blocked(self):
        payload = valid_payload()
        payload["scenes"] = payload["scenes"][:3]
        self.assertFalse(audit_script(payload)["passed"])

    def test_slow_or_padded_short_opening_is_sent_for_repair(self):
        for opening in ("هَلْ تَعْلَمُ أَنَّ لِلْأُخْطُبُوطِ ثَلَاثَةَ قُلُوبٍ.",
                        " ".join(["كلمة"] * 15)):
            payload = valid_payload()
            payload["short"]["scenes"][0]["narration"] = opening
            result = audit_script(payload)
            self.assertTrue(any("أول جملة" in x for x in result["fixable"]), opening)

    def test_missing_media_file_fails_without_running_ffprobe(self):
        result = audit_media(Path("does-not-exist.mp4"), "long")
        self.assertFalse(result["passed"])
        self.assertTrue(result["blocking"])

    def test_nonblocking_thumbnail_failure_does_not_fail_publish_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "quality_report.json"
            write_quality_report([
                {"kind": "script", "blocking": True, "passed": True, "errors": [], "warnings": []},
                {"kind": "thumbnail", "blocking": False, "passed": False,
                 "errors": ["bad image"], "warnings": []},
            ], output)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(report["passed"])
            self.assertTrue(report["attentionRequired"])


if __name__ == "__main__":
    unittest.main()
