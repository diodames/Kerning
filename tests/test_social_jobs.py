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

    def test_workable_and_smartrecruiters_share_ats_ids(self):
        workable = parse_job_url(
            "https://apply.workable.com/j/ABC123",
            title_hint="Product Designer",
        )
        self.assertEqual(workable["id"], "workable:ABC123")
        self.assertIsNone(parse_job_url(
            "https://apply.workable.com/j/ABC123",
            title_hint="Account Executive",
        ))
        sr = parse_job_url(
            "https://jobs.smartrecruiters.com/Ubisoft2/744000167825531-product-designer",
            title_hint="Product Designer",
        )
        self.assertEqual(sr["id"], "smartrecruiters:ubisoft2:744000167825531")

    def test_board_bot_posts_match_board_ids(self):
        kept = parse_job_url(
            "https://uiuxjobsboard.com/job/1743926-senior-graphic-designer-ghent-belgium",
            title_hint="Senior Graphic Designer at Aikido, Ghent, Belgium.",
        )
        self.assertEqual(kept["id"], "uiux:1743926")
        self.assertEqual(kept["company"], "Aikido")
        self.assertIn("Ghent", kept["location"])
        dropped = parse_job_url(
            "https://uiuxjobsboard.com/job/1744826-graphic-designer-new-york-united-states",
            title_hint="Graphic Designer at Equinox, New York, United States.",
        )
        self.assertIsNone(dropped)
        welove = parse_job_url(
            "https://weloveproduct.co/jobs/staff-product-designer-natter-8ca3u0",
            title_hint="Natter is looking for a Staff Product Designer in Remote, Europe",
        )
        self.assertEqual(welove["id"], "welove:staff-product-designer-natter-8ca3u0")
        self.assertIsNone(parse_job_url(
            "https://weloveproduct.co/jobs/senior-product-manager-housecall",
            title_hint="Housecall Pro is looking for a Senior Product Manager in Remote USA",
        ))


if __name__ == "__main__":
    unittest.main()
