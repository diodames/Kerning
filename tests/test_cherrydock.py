"""Cherrydock Europe design board parser."""

import unittest

from kerning_lib.cherrydock import job_to_row, parse_jobs_html


class CherrydockTests(unittest.TestCase):
    def test_parse_and_filter(self):
        html = (
            r'{\"id\":729,\"title\":\"Senior Product Designer - Search\",'
            r'\"company\":\"Elastic\",\"location\":\"Remote\",\"market\":\"lisbon\",'
            r'\"url\":\"https://jobs.ashbyhq.com/elastic/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\",'
            r'\"short_code\":\"5ucgkx\",\"submitted_on\":\"2026-12-10T10:41:08.476+00:00\",'
            r'\"is_active\":true,\"seniority\":\"senior\",\"specialization\":\"product\"}'
            r'{\"id\":1,\"title\":\"Backend Engineer\",\"company\":\"Acme\",'
            r'\"location\":\"Berlin\",\"market\":\"berlin\",'
            r'\"url\":\"https://example.com/eng\",\"short_code\":\"eng1\",'
            r'\"submitted_on\":\"2026-12-10T10:41:08.476+00:00\",'
            r'\"is_active\":true,\"seniority\":\"mid\",\"specialization\":\"engineering\"}'
            r'{\"id\":2,\"title\":\"Brand Designer\",\"company\":\"Peec\",'
            r'\"location\":\"Berlin\",\"market\":\"berlin\",'
            r'\"url\":\"https://example.com/brand\",\"short_code\":\"br1\",'
            r'\"submitted_on\":\"2026-12-10T10:41:08.476+00:00\",'
            r'\"is_active\":false,\"seniority\":\"mid\",\"specialization\":\"brand\"}'
        )
        raw = parse_jobs_html(html)
        self.assertEqual(len(raw), 3)
        kept = [job_to_row(j) for j in raw]
        kept = [k for k in kept if k]
        self.assertEqual(len(kept), 1)
        self.assertIn("Product Designer", kept[0]["title"])
        self.assertEqual(kept[0]["company"], "Elastic")

    def test_cherrydock_fallback_id(self):
        row = job_to_row({
            "id": "42",
            "title": "UX Designer",
            "company": "Inetum",
            "location": "Lisbon",
            "market": "lisbon",
            "url": "https://jobs.example.com/ux",
            "short_code": "abc",
            "submitted_on": "2026-12-01T00:00:00.000+00:00",
            "is_active": True,
            "specialization": "product",
        })
        self.assertEqual(row["id"], "cherrydock:42")
        self.assertEqual(row["source"], "cherrydock")
        self.assertIn("Lisbon", row["location"])


if __name__ == "__main__":
    unittest.main()
