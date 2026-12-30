import unittest

from kerning_lib.http_url import is_http_url
from kerning_lib.jobs import normalize_item
from kerning_lib.pool import empty_pool, upsert_rows


class HttpUrlTests(unittest.TestCase):
    def test_allows_http_and_https_including_uppercase_scheme(self):
        self.assertTrue(is_http_url("https://example.com/a"))
        self.assertTrue(is_http_url("http://example.com/a"))
        self.assertTrue(is_http_url("HTTPS://Example.COM/a"))
        self.assertTrue(is_http_url("HTTP://example.com"))

    def test_rejects_javascript_data_spaces_and_relative(self):
        for url in (
            "javascript:alert(1)",
            "JAVASCRIPT:alert(1)",
            "data:text/html,hi",
            "DATA:text/html,hi",
            " https://example.com/a",
            "https://example.com/a ",
            "https://example.com/a b",
            "https://example.com/\na",
            "//example.com/a",
            "/local",
            "",
            None,
        ):
            self.assertFalse(is_http_url(url), url)


class PoolUrlTests(unittest.TestCase):
    def test_upsert_skips_non_http_urls(self):
        pool, inserted, _ = upsert_rows(empty_pool(), [
            {"url": "javascript:alert(1)", "title": "Bad", "source": "Hacker News"},
            {"url": "data:text/html,hi", "title": "Data", "source": "Hacker News"},
            {"url": "https://example.com/ok", "title": "Ok", "source": "Hacker News"},
        ])
        self.assertEqual(inserted, 1)
        self.assertEqual(len(pool["items"]), 1)
        item = next(iter(pool["items"].values()))
        self.assertEqual(item["url"], "https://example.com/ok")

    def test_upsert_clears_non_http_discussion(self):
        pool, inserted, _ = upsert_rows(empty_pool(), [{
            "url": "https://example.com/ok",
            "title": "Ok",
            "discussion": "javascript:alert(1)",
            "source": "Hacker News",
        }])
        self.assertEqual(inserted, 1)
        item = next(iter(pool["items"].values()))
        self.assertEqual(item["discussion"], "")


class JobsUrlTests(unittest.TestCase):
    def _job(self, url):
        return {
            "id": "greenhouse:x:1",
            "title": "Product Designer",
            "url": url,
        }

    def test_normalize_keeps_http_urls(self):
        self.assertEqual(normalize_item(self._job("https://example.com/j"))["url"], "https://example.com/j")
        self.assertEqual(normalize_item(self._job("HTTP://example.com/j"))["url"], "HTTP://example.com/j")

    def test_normalize_drops_javascript_data_and_spaces(self):
        for url in (
            "javascript:alert(1)",
            "data:text/html,hi",
            "https://example.com/j ob",
            "ftp://example.com/j",
        ):
            self.assertIsNone(normalize_item(self._job(url)), url)
