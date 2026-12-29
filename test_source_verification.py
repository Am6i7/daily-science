import unittest
from unittest.mock import Mock, patch

from source_verification import validate_source_records, verify_source_urls, format_source_records


def valid_sources():
    return [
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
    ]


class SourceVerificationTests(unittest.TestCase):

    def test_structured_sources_render_as_readable_description_text(self):
        rendered = format_source_records(valid_sources())
        self.assertIn("Smithsonian Ocean — Octopuses — https://ocean.si.edu/ocean-life/invertebrates/octopuses", rendered)
        self.assertIn("يدعم:", rendered)
        self.assertIn("Britannica", rendered)

    def test_non_list_sources_render_empty(self):
        self.assertEqual(format_source_records(None), "")

    def test_accepts_two_distinct_trusted_https_sources(self):
        self.assertEqual(validate_source_records(valid_sources()), [])

    def test_rejects_untrusted_or_non_https_urls(self):
        sources = valid_sources()
        sources[0]["url"] = "http://example.com/article"
        sources[1]["url"] = "https://example.org/science"
        errors = validate_source_records(sources)
        self.assertTrue(any("HTTPS" in item or "غير موجود" in item for item in errors))

    def test_requires_claim_support_description(self):
        sources = valid_sources()
        sources[0]["supports"] = "أخطبوط"
        errors = validate_source_records(sources)
        self.assertTrue(any("لا يحدد الادعاء" in item for item in errors))

    @patch("source_verification.requests.get")
    def test_live_check_accepts_reachable_pages(self, get):
        get.side_effect = [
            Mock(status_code=200, url=valid_sources()[0]["url"]),
            Mock(status_code=200, url=valid_sources()[1]["url"]),
        ]
        errors, checked = verify_source_urls(valid_sources())
        self.assertEqual(errors, [])
        self.assertEqual(len(checked), 2)

    @patch("source_verification.requests.get")
    def test_live_check_blocks_unavailable_page(self, get):
        get.side_effect = [
            Mock(status_code=404, url=valid_sources()[0]["url"]),
            Mock(status_code=200, url=valid_sources()[1]["url"]),
        ]
        errors, checked = verify_source_urls(valid_sources())
        self.assertTrue(any("HTTP 404" in item for item in errors))
        self.assertEqual(len(checked), 1)


if __name__ == "__main__":
    unittest.main()
