import json
import tempfile
import unittest
from pathlib import Path

from media_quality import audit_media, audit_script, ensure_hashtags, write_quality_report


def valid_payload():
    long_scenes = []
    for i in range(8):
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
        "sources": [
            {
                "title": "Smithsonian Ocean — Octopuses",
                "url": "https://ocean.si.edu/ocean-life/invertebrates/octopuses",
                "supports": "تشريح الأخطبوط وعدد قلوبه ووظائفها الأساسية.",
            },
            {
                "title": "Encyclopaedia Britannica — Octopus",
                "url": "https://www.britannica.com/animal/octopus-mollusk",
                "supports": "خصائص الأخطبوط التشريحية وسلوكه وتكيفاته البحرية.",
            },
        ],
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
    def test_hashtags_are_completed_from_tags(self):
        tags = ["البوم", "عين البوم", "owl", "طيور"]
        self.assertEqual(ensure_hashtags("وصف", tags), "وصف\n#البوم #عين_البوم #طيور")
        self.assertEqual(ensure_hashtags("وصف #a #b #c", tags), "وصف #a #b #c")
        self.assertEqual(ensure_hashtags("d", tags, arabic=False), "d\n#owl")

    def test_top_list_needs_four_subjects_and_four_sources(self):
        payload = valid_payload()
        payload["format"] = "top_list"
        result = audit_script(payload, expected_format="top_list")
        self.assertFalse(result["passed"])
        names = ["owl", "octopus", "chameleon", "axolotl"]
        for i, scene in enumerate(payload["scenes"]):
            scene["subject_en"] = names[i % 4]
        for scene in payload["short"]["scenes"]:
            scene["subject_en"] = "axolotl"
        payload["sources"] = payload["sources"] + [
            {**s, "url": s["url"] + "-2"} for s in payload["sources"]]
        result = audit_script(payload, expected_format="top_list")
        self.assertTrue(result["passed"], result["errors"] + result["fixable"])

    def test_valid_script_passes_constraints(self):
        result = audit_script(valid_payload())
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["metrics"]["longWordCount"], 272)
        self.assertEqual(result["metrics"]["shortWordCount"], 60)

    def test_short_with_wrong_word_count_is_blocked(self):
        payload = valid_payload()
        payload["short"]["scenes"] = payload["short"]["scenes"][:2]
        result = audit_script(payload)
        self.assertFalse(result["passed"])
        self.assertTrue(any("55–70" in item or "4 مشاهد" in item for item in result["errors"]))


    def test_selected_format_must_match_expected_format(self):
        result = audit_script(valid_payload(), expected_format="what_if")
        self.assertFalse(result["passed"])
        self.assertTrue(any("النمط لا يطابق" in item for item in result["errors"]))

    def test_what_if_requires_four_causal_stages(self):
        payload = valid_payload()
        payload["format"] = "what_if"
        result = audit_script(payload, expected_format="what_if")
        self.assertFalse(result["passed"])
        self.assertTrue(any("أربع مراحل سببية" in item for item in result["errors"]))

    def test_what_if_accepts_ordered_scene_linked_chain(self):
        payload = valid_payload()
        payload["format"] = "what_if"
        payload["what_if_chain"] = [
            {"stage": "premise", "scene_index": 1, "cause": "نفترض تغيرًا محددًا في البيئة الأساسية للنظام", "effect": "يبدأ النظام بالتأثر مباشرة وفق الآلية المعروفة", "confidence": "established"},
            {"stage": "immediate_effect", "scene_index": 3, "cause": "التغير الأول يعطل وظيفة تعتمد على هذا العامل", "effect": "تظهر نتيجة مباشرة يمكن تفسيرها بالآلية العلمية", "confidence": "model_based"},
            {"stage": "secondary_effect", "scene_index": 5, "cause": "النتيجة المباشرة تغيّر تفاعل عناصر أخرى في النظام", "effect": "تنتج عنها آثار متتابعة لا تحدث بصورة مستقلة", "confidence": "model_based"},
            {"stage": "systemic_consequence", "scene_index": 8, "cause": "تتراكم الآثار السابقة لتغيّر توازن النظام الأوسع", "effect": "تظهر النتيجة النهائية مع توضيح حدود هذا الافتراض", "confidence": "speculative"},
        ]
        result = audit_script(payload, expected_format="what_if")
        self.assertFalse(any("what_if_chain" in item or "مراحل ماذا لو" in item for item in result["errors"]), result["errors"])

    def test_what_if_chain_rejects_out_of_order_steps(self):
        payload = valid_payload()
        payload["format"] = "what_if"
        payload["what_if_chain"] = [
            {"stage": "immediate_effect", "scene_index": 1, "cause": "سبب علمي محدد ومذكور ضمن سياق السرد", "effect": "نتيجة مباشرة مرتبطة بالسبب السابق في السيناريو", "confidence": "established"},
            {"stage": "premise", "scene_index": 3, "cause": "فرضية محددة تغير أحد عوامل النظام الأساسي", "effect": "الأثر الذي تتوقعه الآلية المعروفة بعد التغيير", "confidence": "model_based"},
            {"stage": "secondary_effect", "scene_index": 5, "cause": "الأثر المباشر يغير تفاعل عناصر النظام الأخرى", "effect": "تظهر نتيجة ثانية مترابطة مع التغير الأول", "confidence": "model_based"},
            {"stage": "systemic_consequence", "scene_index": 8, "cause": "تتجمع النتائج لتؤثر في النظام الأكبر كله", "effect": "تظهر النتيجة النهائية مع بيان حدود الاستنتاج", "confidence": "speculative"},
        ]
        result = audit_script(payload, expected_format="what_if")
        self.assertTrue(any("ترتيب مراحل ماذا لو" in item for item in result["errors"]))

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
