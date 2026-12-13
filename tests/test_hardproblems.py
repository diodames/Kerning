"""Hard Problems remote-Europe filter."""

import unittest

from kerning_lib.hardproblems import job_to_row, parse_jobs_html, remote_europe


class HardProblemsTests(unittest.TestCase):
    def test_remote_europe_filter(self):
        self.assertTrue(remote_europe("Remote (UK-based)", "UK"))
        self.assertTrue(remote_europe("Remote", "Germany"))
        self.assertTrue(remote_europe("Remote (Europe)", ""))
        self.assertFalse(remote_europe("Remote (US-based)", "USA"))
        self.assertFalse(remote_europe("Remote", "USA"))
        self.assertFalse(remote_europe("Hybrid (London)", "UK"))
        self.assertFalse(remote_europe("", "UK"))

    def test_parse_and_map(self):
        html = (
            r'{\"url\":\"https://jobs.ashbyhq.com/acme/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\",'
            r'\"city\":\"\",'
            r'\"date\":\"2026-12-10T00:00:00.000Z\",'
            r'\"role\":\"Product design\",'
            r'\"title\":\"Senior Product Designer\",'
            r'\"remote\":\"Remote (UK-based)\",'
            r'\"salary\":\"n/a\",'
            r'\"sector\":\"Health\",'
            r'\"company\":\"Acme Health\",'
            r'\"country\":\"UK\"}'
            r'{\"url\":\"https://example.com/us-role\",'
            r'\"city\":\"\",'
            r'\"date\":\"2026-12-10T00:00:00.000Z\",'
            r'\"role\":\"Product design\",'
            r'\"title\":\"Product Designer\",'
            r'\"remote\":\"Remote (US-based)\",'
            r'\"salary\":\"n/a\",'
            r'\"sector\":\"Health\",'
            r'\"company\":\"Yankee\",'
            r'\"country\":\"USA\"}'
        )
        raw = parse_jobs_html(html)
        self.assertEqual(len(raw), 2)
        kept = [job_to_row(j) for j in raw]
        kept = [k for k in kept if k]
        self.assertEqual(len(kept), 1)
        self.assertIn("ashby:acme:", kept[0]["id"])
        self.assertIn("UK", kept[0]["location"])


if __name__ == "__main__":
    unittest.main()
