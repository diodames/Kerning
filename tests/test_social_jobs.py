"""Social job URL parsing — no network."""

import unittest

from kerning_lib.social_jobs import parse_job_url


class ParseJobUrlTests(unittest.TestCase):
    def test_greenhouse(self):
        item = parse_job_url(
            "https://boards.greenhouse.io/figma/jobs/4477407942",
            title_hint="Product Designer",
            posted_at=1700000000,
        )
        self.assertEqual(item["id"], "greenhouse:figma:4477407942")
        self.assertEqual(item["source"], "greenhouse")
        self.assertEqual(item["company"], "Figma")
        self.assertEqual(item["title"], "Product Designer")

    def test_ashby(self):
        item = parse_job_url(
            "https://jobs.ashbyhq.com/linear/abc-def-123",
            title_hint="Staff Product Designer",
        )
        self.assertEqual(item["id"], "ashby:linear:abc-def-123")
        self.assertEqual(item["source"], "ashby")

    def test_lever(self):
        item = parse_job_url(
            "https://jobs.lever.co/palantir/xyz789",
            title_hint="Product Designer",
        )
        self.assertEqual(item["id"], "lever:palantir:xyz789")

    def test_linkedin_design_title(self):
        item = parse_job_url(
            "https://www.linkedin.com/jobs/view/senior-product-designer-4477407942",
            title_hint="Senior Product Designer",
        )
        self.assertEqual(item["id"], "linkedin:4477407942")

    def test_linkedin_rejects_offtopic_title(self):
        item = parse_job_url(
            "https://www.linkedin.com/jobs/view/4477407942",
            title_hint="Account Executive",
        )
        self.assertIsNone(item)

    def test_non_job_url(self):
        self.assertIsNone(parse_job_url("https://example.com/blog"))


if __name__ == "__main__":
    unittest.main()
