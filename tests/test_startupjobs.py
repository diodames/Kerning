"""StartupJobs.cz sitemap filter + JobPosting mapping."""

import unittest

from kerning_lib.startupjobs import (
    extract_jobposting,
    jobposting_to_row,
    list_offer_urls,
    _slug_looks_design,
)
from kerning_lib.jobs import design_title, drop_absent_source, empty_jobs, upsert_jobs


class StartupJobsTests(unittest.TestCase):
    def test_slug_filter(self):
        self.assertTrue(
            _slug_looks_design(
                "https://www.startupjobs.cz/nabidka/110053/senior-ux-product-designer-liiiv-prague"
            )
        )
        self.assertTrue(
            _slug_looks_design(
                "https://www.startupjobs.cz/nabidka/109783/produktovy-designer"
            )
        )
        self.assertFalse(
            _slug_looks_design(
                "https://www.startupjobs.cz/nabidka/109835/obchodnik-m-z-pro-mezinarodni-prodej-luxusnich-vozu"
            )
        )
        self.assertFalse(
            _slug_looks_design(
                "https://www.startupjobs.cz/nabidka/1/it-business-analyst-solution-designer-ai"
            )
        )

    def test_list_offer_urls(self):
        xml = """<?xml version="1.0"?>
        <urlset>
          <url><loc>https://www.startupjobs.cz/nabidka/1/senior-ux-product-designer</loc></url>
          <url><loc>https://www.startupjobs.cz/nabidka/2/python-developer-prague</loc></url>
          <url><loc>https://www.startupjobs.cz/nabidka/3/graphic-designer-print</loc></url>
        </urlset>
        """
        urls = list_offer_urls(xml)
        self.assertEqual(len(urls), 2)
        self.assertIn("senior-ux-product-designer", urls[0])

    def test_extract_and_map(self):
        html = (
            '<script type="application/ld+json">'
            '{"@context":"https://schema.org","@graph":[{'
            '"@type":"JobPosting",'
            '"title":"Senior UX / Product Designer",'
            '"url":"https://www.startupjobs.cz/nabidka/110053/x",'
            '"datePosted":"2026-12-08T20:11:20.000Z",'
            '"hiringOrganization":{"@type":"Organization","name":"CreativeDock"},'
            '"identifier":{"@type":"PropertyValue","value":"110053"},'
            '"jobLocation":{"@type":"Place","address":{'
            '"@type":"PostalAddress","addressLocality":"Praha","addressCountry":"CZ"}}'
            "}]}</script>"
        )
        obj = extract_jobposting(html)
        self.assertIsNotNone(obj)
        row = jobposting_to_row(obj)
        self.assertEqual(row["id"], "startupjobs:110053")
        self.assertEqual(row["company"], "CreativeDock")
        self.assertEqual(row["source"], "startupjobs")
        self.assertIn("Praha", row["location"])

    def test_czech_design_titles(self):
        self.assertTrue(design_title("Produktový designer"))
        self.assertTrue(design_title("Grafický designér"))
        self.assertTrue(design_title("Creative Director"))
        self.assertTrue(design_title("Webdesigner"))

    def test_drop_absent_startupjobs(self):
        from datetime import datetime, timezone

        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        store, _, _ = upsert_jobs(
            empty_jobs(),
            [
                {
                    "id": "startupjobs:1",
                    "title": "Product Designer",
                    "company": "A",
                    "location": "Praha",
                    "url": "https://www.startupjobs.cz/nabidka/1/x",
                    "source": "startupjobs",
                    "posted_at": now.timestamp(),
                },
                {
                    "id": "startupjobs:2",
                    "title": "UX Designer",
                    "company": "B",
                    "location": "Praha",
                    "url": "https://www.startupjobs.cz/nabidka/2/x",
                    "source": "startupjobs",
                    "posted_at": now.timestamp(),
                },
                {
                    "id": "greenhouse:figma:9",
                    "title": "Product Designer",
                    "company": "Figma",
                    "location": "London",
                    "url": "https://boards.greenhouse.io/figma/jobs/9",
                    "source": "greenhouse",
                    "posted_at": now.timestamp(),
                },
            ],
            now=now,
        )
        store, closed = drop_absent_source(store, "startupjobs", ["startupjobs:1"])
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["id"], "startupjobs:2")
        ids = {it["id"] for it in store["items"]}
        self.assertEqual(ids, {"startupjobs:1", "greenhouse:figma:9"})


if __name__ == "__main__":
    unittest.main()
