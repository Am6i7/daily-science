import unittest
from unittest.mock import Mock, patch

from source_verification import validate_source_records, verify_source_urls, format_source_records, repair_sources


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

    @patch("source_verification.requests.get")
    def test_repair_replaces_only_blocked_source(self, get):
        def fake(url, **_):
            return Mock(status_code=403 if "britannica" in url else 200, url=url)
        get.side_effect = fake
        good, bad = valid_sources()
        new = {**bad, "url": "https://science.nasa.gov/earth/facts/"}
        blocked = set()
        sources, checked = repair_sources([good, bad], lambda kept, b: [new], blocked)
        self.assertEqual([s["url"] for s in sources], [good["url"], new["url"]])
        self.assertEqual(blocked, {bad["url"]})
        self.assertTrue(all(c["verified"] for c in checked))

    @patch("source_verification.requests.get")
    def test_repair_gives_up_when_nothing_opens(self, get):
        get.return_value = Mock(status_code=403, url="https://ocean.si.edu/x")
        self.assertIsNone(repair_sources(valid_sources(), lambda kept, b: [], set()))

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
        self.assertEqual(len(checked), 2)
        self.assertFalse(checked[0]["verified"])
        self.assertEqual(checked[0]["verificationStatus"], "http_404")
        self.assertTrue(checked[1]["verified"])

    @patch("source_verification.requests.get")
    def test_403_retries_with_a_second_browser_identity(self, get):
        sources = valid_sources()
        get.side_effect = [
            Mock(status_code=200, url=sources[0]["url"]),
            Mock(status_code=403, url=sources[1]["url"]),
            Mock(status_code=200, url=sources[1]["url"]),
        ]
        errors, checked = verify_source_urls(sources)
        self.assertEqual(errors, [])
        self.assertTrue(checked[1]["verified"])
        self.assertEqual([x["status"] for x in checked[1]["attempts"]], [403, 200])
        self.assertIn("Chrome/", get.call_args_list[1].kwargs["headers"]["User-Agent"])
        self.assertIn("Firefox/", get.call_args_list[2].kwargs["headers"]["User-Agent"])

    @patch("source_verification.requests.get")
    def test_persistent_403_remains_blocking_and_records_the_url(self, get):
        sources = valid_sources()
        get.side_effect = [
            Mock(status_code=200, url=sources[0]["url"]),
            Mock(status_code=403, url=sources[1]["url"]),
            Mock(status_code=403, url=sources[1]["url"]),
        ]
        errors, checked = verify_source_urls(sources)
        self.assertTrue(any("HTTP 403" in item and sources[1]["url"] in item for item in errors))
        self.assertEqual(checked[1]["url"], sources[1]["url"])
        self.assertFalse(checked[1]["verified"])
        self.assertEqual(checked[1]["verificationStatus"], "http_403")
        self.assertEqual(len(checked[1]["attempts"]), 2)


if __name__ == "__main__":
    unittest.main()
