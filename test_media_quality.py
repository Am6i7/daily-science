import json
import tempfile
import unittest
from pathlib import Path

from media_quality import audit_media, audit_script, write_quality_report


def valid_payload():
    long_scenes = []
    for i in range(9):
        line = " ".join(
            ["هذه", f"معلومة{i}", "توضح", "كيف", "تتغير", "الظاهرة", "عندما", f"يتحرك{i}", "النظام", "بسرعة"] * 3
            + ["وهذا", "يحدث", "بسبب", f"عامل{i}"]
        )
        long_scenes.append({
            "narration": line,
            "visual_query_en": "space stars",
            "chapter": f"الفصل {i}",
        })
    short_lines = [
        "لِلْأُخْطُبُوطِ ثَلَاثَةُ قُلُوبٍ تَنْبِضُ دَاخِلَهُ. اثنان يرسلان الدم نحو الخياشيم والثالث يغذي بقية الجسم باستمرار",
        "دمه أزرق لأن بروتين الهيموسيانين يحمل الأكسجين باستخدام النحاس بدل الحديد في خلايا الدم عنده",
        "أذرعه تملك شبكة أعصاب واسعة وتستطيع تذوق الأشياء بملامستها دون الاعتماد الكامل على الدماغ المركزي",
        "يبدل لونه وملمسه ليختفي بين الصخور والشعاب البحرية. فأي قدرة تراها الأدهش برأيك ولماذا تختارها؟",
    ]
    return {
        "format": "unusual_creature",
        "topic": "غرائب الأخطبوط",
        "title": "كيف يعيش الأخطبوط بقلوبه الثلاثة؟",
        "description": "شرح علمي مبسط عن الأخطبوط.",
        "sources": ["Smithsonian — si.edu", "Britannica — britannica.com"],
        "tags": ["أخطبوط", "أحياء", "محيط", "كائنات", "علم", "بحر", "حيوانات", "علوم"],
        "thumb_text": "نبض غريب",
        "scenes": long_scenes,
        "short": {
            "title": "لماذا دمه أزرق؟",
            "description": "حقائق غريبة عن الأخطبوط.",
            "hook_text": "لماذا يملك ثلاثة قلوب؟",
            "thumb_text": "دم أزرق",
            "scenes": [
                {"narration": line, "visual_query_en": "octopus ocean"}
                for line in short_lines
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

    def test_short_narration_requires_repair_before_publishing(self):
        # A short script outside the target length must be repaired before publication.
        payload = valid_payload()
        for i, scene in enumerate(payload["scenes"]):
            scene["narration"] = " ".join([f"معلومة{i}"] * 27)
        result = audit_script(payload)
        self.assertFalse(result["passed"])
        self.assertTrue(result["fixable"])

    def test_duplicate_sentences_are_blocked(self):
        payload = valid_payload()
        payload["scenes"][1]["narration"] = payload["scenes"][0]["narration"]
        result = audit_script(payload)
        self.assertTrue(any("جملة مكررة" in item for item in result["errors"]))

    def test_last_short_sentence_must_be_a_comment_question(self):
        payload = valid_payload()
        payload["short"]["scenes"][-1]["narration"] = "هذه نهاية لا تطرح سؤالًا على الجمهور."
        result = audit_script(payload)
        self.assertTrue(any("سؤال ذكي" in item for item in result["fixable"]))

    def test_thumbnail_phrase_must_not_repeat_the_title(self):
        payload = valid_payload()
        payload["thumb_text"] = "كيف يعيش"
        result = audit_script(payload)
        self.assertTrue(any("يكرر جزءًا من العنوان" in item for item in result["fixable"]))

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
            self.assertTrue(any("افتتاح" in x or "أول جملة" in x for x in result["fixable"]), opening)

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
