import json
import unittest
from types import SimpleNamespace

from media_qc import fit_frame_filter, validate_short_payload, validate_media_file


def scenes(words=70, count=4):
    phrases = [
        "يملك هذا الكائن قدرة علمية مدهشة للغاية",
        "ويستخدمها بطريقة لم يتوقعها العلماء من قبل",
        "ثم تكشف التجارب سبب هذه الظاهرة الغريبة",
        "وهكذا نفهم كيف تعمل هذه الآلية الطبيعية",
        "وهذه هي المفاجأة التي تكمل القصة العلمية",
    ]
    out = []
    for i in range(count):
        out.append({"narration": phrases[i], "visual_query_en": "octopus underwater"})
    current = sum(len(x["narration"].split()) for x in out)
    while current < words:
        out[-1]["narration"] += " ويضيف ذلك دليلاً مهماً لفهم الظاهرة"
        current = sum(len(x["narration"].split()) for x in out)
    return out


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
        short = {"scenes": scenes(70, 4)}
        self.assertEqual(validate_short_payload(short), 70)

    def test_rejects_wrong_scene_count(self):
        with self.assertRaisesRegex(ValueError, "4 to 5"):
            validate_short_payload({"scenes": scenes(70, 3)})

    def test_rejects_too_few_words(self):
        with self.assertRaisesRegex(ValueError, "60 to 90"):
            validate_short_payload({"scenes": scenes(30, 4)})

    def test_rejects_opening_over_eight_words(self):
        ss = scenes(70, 4)
        ss[0]["narration"] = "هذه جملة افتتاحية طويلة جداً تتكون من أكثر من ثماني كلمات"
        with self.assertRaisesRegex(ValueError, "no more than 8"):
            validate_short_payload({"scenes": ss})


class RenderedMediaTests(unittest.TestCase):
    def test_requires_both_streams_and_runs_decode_check(self):
        calls = []
        payload = {"format": {"duration": "42.5"},
                   "streams": [{"codec_type": "video", "width": 1080, "height": 1920},
                               {"codec_type": "audio", "sample_rate": "44100"}]}
        def runner(args, **kwargs):
            calls.append(args[0])
            if args[0] == "ffprobe":
                return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        self.assertEqual(validate_media_file("fake.mp4", runner=runner), 42.5)
        self.assertEqual(calls, ["ffprobe", "ffmpeg"])

    def test_accepts_exact_vertical_short_dimensions(self):
        payload = {"format": {"duration": "42.5"},
                   "streams": [{"codec_type": "video", "width": 1080, "height": 1920},
                               {"codec_type": "audio", "sample_rate": "44100"}]}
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
        payload = {"format": {"duration": "42.5"},
                   "streams": [{"codec_type": "video", "width": 1920, "height": 1080},
                               {"codec_type": "audio", "sample_rate": "44100"}]}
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
        payload = {"format": {"duration": "9"},
                   "streams": [{"codec_type": "audio", "sample_rate": "44100"}]}
        def runner(args, **kwargs):
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
        with self.assertRaisesRegex(ValueError, "both video and audio"):
            validate_media_file("audio.mp4", runner=runner)


if __name__ == "__main__":
    unittest.main()
