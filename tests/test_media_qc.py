import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from media_qc import (
    ass_style_line,
    fit_frame_filter,
    validate_long_file,
    validate_long_payload,
    validate_media_file,
    validate_short_payload,
)


def scenes(words=70, count=4):
    phrases = [
        "يملك هذا الكائن قدرة علمية مدهشة للغاية",
        "ويستخدمها بطريقة لم يتوقعها العلماء من قبل",
        "ثم تكشف التجارب سبب هذه الظاهرة الغريبة",
        "وهكذا نفهم كيف تعمل هذه الآلية الطبيعية",
        "وهذه هي المفاجأة التي تكمل القصة العلمية",
    ]
    result = [{"narration": phrases[i], "visual_query_en": "octopus underwater"}
              for i in range(count)]
    current = sum(len(item["narration"].split()) for item in result)
    while current < words:
        result[-1]["narration"] += " ويضيف ذلك دليلاً مهماً لفهم الظاهرة"
        current = sum(len(item["narration"].split()) for item in result)
    return result


def valid_long_payload():
    sentence_one = "هذه حقيقة علمية مهمة تكشف سر هذا الكائن وتوضح كيف تعمل هذه الآلية الطبيعية بصورة دقيقة للغاية"
    sentence_two = "وتبين التجربة السبب الحقيقي وراء هذه الظاهرة وتربط الأدلة بطريقة سهلة يفهمها المشاهد من دون تعقيد، وتؤكد النتائج أن التفاصيل الصغيرة تغير فهمنا الكامل للموضوع"
    narration = sentence_one + ". " + sentence_two + "."
    short_narration = "هذه حقيقة مدهشة. ويكشف العلماء كيف تعمل هذه الآلية الطبيعية، وما السبب الذي يجعل هذا الكائن مختلفًا عن غيره."
    return {
        "topic": "أسرار الأخطبوط",
        "title": "لماذا يملك الأخطبوط أكثر من قلب؟",
        "title_en": "Why Does an Octopus Have More Than One Heart?",
        "title_es": "¿Por qué el pulpo tiene varios corazones?",
        "title_pt": "Por que o polvo tem vários corações?",
        "description": "سطر أول.\\nسطر ثانٍ.\\nسطر ثالث.",
        "description_en": "First line.\\nSecond line.\\nThird line.",
        "description_es": "Primera línea.\\nSegunda línea.\\nTercera línea.",
        "description_pt": "Primeira linha.\\nSegunda linha.\\nTerceira linha.",
        "tags": ["أخطبوط", "بحر", "أحياء", "علوم", "octopus", "ocean", "biology", "science"],
        "sources": ["Smithsonian — smithsonianmag.com", "NOAA — noaa.gov"],
        "thumb_text": "تسعة أدمغة؟",
        "thumb_art_prompt": "Cinematic close-up of a glowing octopus in dark water, dramatic cyan and orange lighting, realistic photography, empty dark space for title",
        "thumb_query_en": "octopus",
        "subject_en": "octopus",
        "thumb_accent": "#00E5FF",
        "scenes": [
            {"narration": narration, "visual_query_en": "octopus underwater", "chapter": "كشف السر"}
            for _ in range(8)
        ],
        "short": {
            "title": "الحقيقة الغريبة عن الأخطبوط",
            "title_en": "The Strange Truth About Octopuses",
            "title_es": "La extraña verdad sobre los pulpos",
            "title_pt": "A verdade estranha sobre os polvos",
            "hook_text": "تسعة أدمغة؟",
            "description": "سطر أول.\\nسطر ثانٍ.",
            "description_en": "First line.\\nSecond line.",
            "description_es": "Primera línea.\\nSegunda línea.",
            "description_pt": "Primeira linha.\\nSegunda linha.",
            "scenes": [
                {"narration": short_narration, "visual_query_en": "octopus underwater"}
                for _ in range(4)
            ],
        },
    }


class AssStyleTests(unittest.TestCase):
    def test_subtitle_style_uses_valid_ass_field_order(self):
        fields = ass_style_line("Sub", 64, "&H00FFFFFF", 5, 2, 2, 80).split(",")
        self.assertEqual(len(fields), 15)
        self.assertEqual(fields[0], "Sub")
        self.assertEqual(fields[1], "Noto Naskh Arabic")
        self.assertEqual(fields[2], "64")
        self.assertEqual(fields[6], "1")
        self.assertEqual(fields[7], "1")
        self.assertEqual(fields[10], "2")
        self.assertEqual(fields[13], "80")
        self.assertEqual(fields[14], "1")

    def test_hook_style_uses_top_center_alignment(self):
        fields = ass_style_line("Hook", 86, "&H0000DDFF", 7, 8, 8, 260).split(",")
        self.assertEqual(len(fields), 15)
        self.assertEqual(fields[10], "8")
        self.assertEqual(fields[13], "260")

    def test_rejects_invalid_ass_alignment(self):
        with self.assertRaisesRegex(ValueError, "alignment"):
            ass_style_line("Sub", 64, "&H00FFFFFF", 5, 2, 0, 80)


class FrameFitFilterTests(unittest.TestCase):
    def test_portrait_layout_keeps_entire_source_in_foreground(self):
        filters = fit_frame_filter(1080, 1920)
        self.assertIn("force_original_aspect_ratio=decrease[fgf]", filters)
        self.assertIn("boxblur=20:2[bgf]", filters)
        self.assertIn("[bgf][fgf]overlay=", filters)
        self.assertIn("setsar=1,fps=30", filters)

    def test_landscape_layout_also_preserves_full_source(self):
        filters = fit_frame_filter(1280, 720)
        self.assertIn("scale=1280:720:force_original_aspect_ratio=decrease[fgf]", filters)

    def test_rejects_invalid_frame_dimensions(self):
        with self.assertRaisesRegex(ValueError, "must be positive"):
            fit_frame_filter(0, 1920)


class ShortPayloadTests(unittest.TestCase):
    def test_accepts_valid_short(self):
        self.assertEqual(validate_short_payload({"scenes": scenes(70, 4)}), 70)

    def test_rejects_wrong_scene_count(self):
        with self.assertRaisesRegex(ValueError, "4 to 5"):
            validate_short_payload({"scenes": scenes(70, 3)})

    def test_rejects_too_few_words(self):
        with self.assertRaisesRegex(ValueError, "60 to 90"):
            validate_short_payload({"scenes": scenes(30, 4)})

    def test_rejects_opening_over_eight_words(self):
        short_scenes = scenes(70, 4)
        short_scenes[0]["narration"] = "هذه جملة افتتاحية طويلة جداً تتكون من أكثر من ثماني كلمات"
        with self.assertRaisesRegex(ValueError, "no more than 8"):
            validate_short_payload({"scenes": short_scenes})



class FullPayloadContractTests(unittest.TestCase):
    def test_accepts_complete_long_and_short_payload(self):
        self.assertEqual(validate_long_payload(valid_long_payload()), 336)

    def test_rejects_missing_translation(self):
        payload = valid_long_payload()
        del payload["title_pt"]
        with self.assertRaisesRegex(ValueError, "title_pt"):
            validate_long_payload(payload)

    def test_rejects_wrong_long_word_count(self):
        with self.assertRaisesRegex(ValueError, "350 to 380 words"):
            validate_long_payload(valid_long_payload(), min_words=350, max_words=380)

    def test_rejects_visual_query_that_is_not_short_english_phrase(self):
        payload = valid_long_payload()
        payload["scenes"][0]["visual_query_en"] = "أخطبوط underwater"
        with self.assertRaisesRegex(ValueError, "English words only"):
            validate_long_payload(payload)

    def test_rejects_missing_sources(self):
        payload = valid_long_payload()
        payload["sources"] = []
        with self.assertRaisesRegex(ValueError, "sources must contain 2 to 4"):
            validate_long_payload(payload)


class LongFormMediaTests(unittest.TestCase):
    def runner_for(self, width, height):
        payload = {
            "format": {"duration": "125.0"},
            "streams": [
                {"codec_type": "video", "width": width, "height": height},
                {"codec_type": "audio", "sample_rate": "44100"},
            ],
        }

        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return runner

    def test_accepts_exact_landscape_long_dimensions(self):
        self.assertEqual(validate_long_file("long.mp4", runner=self.runner_for(1280, 720)), 125.0)

    def test_rejects_portrait_or_wrong_long_dimensions(self):
        with self.assertRaisesRegex(ValueError, "must be 1280x720"):
            validate_long_file("wrong-long.mp4", runner=self.runner_for(1080, 1920))


class RenderedMediaTests(unittest.TestCase):
    def test_requires_both_streams_and_runs_decode_check(self):
        calls = []
        payload = {
            "format": {"duration": "42.5"},
            "streams": [
                {"codec_type": "video", "width": 1080, "height": 1920},
                {"codec_type": "audio", "sample_rate": "44100"},
            ],
        }

        def runner(args, **kwargs):
            calls.append(args)
            if args[0] == "ffprobe":
                return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertEqual(validate_media_file("fake.mp4", runner=runner), 42.5)
        self.assertEqual([call[0] for call in calls], ["ffprobe", "ffmpeg"])
        self.assertIn("-xerror", calls[1])
        self.assertIn("0:v:0", calls[1])
        self.assertIn("0:a:0", calls[1])

    def test_accepts_exact_vertical_short_dimensions(self):
        payload = {
            "format": {"duration": "42.5"},
            "streams": [
                {"codec_type": "video", "width": 1080, "height": 1920},
                {"codec_type": "audio", "sample_rate": "44100"},
            ],
        }

        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertEqual(
            validate_media_file("short.mp4", runner=runner,
                                expected_width=1080, expected_height=1920),
            42.5,
        )

    def test_rejects_wrong_short_dimensions_before_decode(self):
        payload = {
            "format": {"duration": "42.5"},
            "streams": [
                {"codec_type": "video", "width": 1920, "height": 1080},
                {"codec_type": "audio", "sample_rate": "44100"},
            ],
        }
        calls = []

        def runner(args, **kwargs):
            calls.append(args[0])
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

        with self.assertRaisesRegex(ValueError, "must be 1080x1920, got 1920x1080"):
            validate_media_file("wrong.mp4", runner=runner,
                                expected_width=1080, expected_height=1920)
        self.assertEqual(calls, ["ffprobe"])

    def test_rejects_incomplete_expected_dimensions(self):
        with self.assertRaisesRegex(ValueError, "provided together"):
            validate_media_file("short.mp4", expected_width=1080)

    def test_rejects_audio_only_file(self):
        payload = {
            "format": {"duration": "9"},
            "streams": [{"codec_type": "audio", "sample_rate": "44100"}],
        }

        def runner(args, **kwargs):
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

        with self.assertRaisesRegex(ValueError, "both video and audio"):
            validate_media_file("audio.mp4", runner=runner)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "FFmpeg and ffprobe are required for render integration")
class FFmpegFilterIntegrationTests(unittest.TestCase):
    def test_real_landscape_source_renders_as_full_size_vertical_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            rendered = Path(directory) / "short.mp4"
            generated = subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i",
                 "testsrc2=size=1920x1080:rate=15:duration=0.4",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 str(source)],
                capture_output=True, text=True,
            )
            self.assertEqual(generated.returncode, 0, generated.stderr[-2000:])

            result = subprocess.run(
                ["ffmpeg", "-y", "-i", str(source), "-vf",
                 fit_frame_filter(1080, 1920, fps=15, enhance=False),
                 "-frames:v", "6", "-an", "-c:v", "libx264",
                 "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(rendered)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-3000:])

            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "json", str(rendered)],
                capture_output=True, text=True,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr[-2000:])
            dimensions = json.loads(probe.stdout)["streams"][0]
            self.assertEqual((dimensions["width"], dimensions["height"]), (1080, 1920))


if __name__ == "__main__":
    unittest.main()
