"""UX Jobs Weekly + Design Scramble parsers."""

import unittest

from kerning_lib.newsletter_jobs import (
    extract_design_scramble_jobs,
    extract_uxjobs_entries,
    list_design_scramble_posts,
    list_design_scramble_sitemap,
)


class NewsletterJobsTests(unittest.TestCase):
    def test_uxjobs_europe_lines(self):
        html = """
        <p>🇨🇿 Czechia (1)</p>
        <p>#Prague 🇨🇿 Senior Product Designer - Acme
        https://jobs.ashbyhq.com/acme/11111111-1111-1111-1111-111111111111</p>
        <p>#remote 🌍 #US 🇺🇸 Lead Product Designer - Yankee
        https://job-boards.greenhouse.io/yankee/jobs/999</p>
        <p>#Berlin 🇩🇪 UX Designer - Klein
        https://example.com/jobs/ux-designer-berlin</p>
        """
        rows = extract_uxjobs_entries(html, posted_at=1700000000)
        ids = {r["id"] for r in rows}
        titles = {r["title"] for r in rows}
        self.assertTrue(any("ashby:acme:" in i for i in ids))
        self.assertTrue(any("UX Designer" in t for t in titles))
        self.assertFalse(any("Yankee" in t for t in titles))

    def test_design_scramble_europe_filter(self):
        html = """
        <a href="https://www.lego.com/careers/job/design-manager-denmark">
          Design Manager - The LEGO Group, Denmark
        </a>
        <a href="https://careers.roblox.com/jobs/123">
          Senior Product Designer - Roblox, USA
        </a>
        <a href="https://moosetoys.taleo.net/careersection/jobdetail.ftl?job=1">
          Senior Product Designer (6 months) - Moose Toys - USA
        </a>
        <a href="https://jobs.ashbyhq.com/lovable/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee">
          Product Designer - Lovable, Remote Europe
        </a>
        <a href="https://example.com/jobs/graphic">Graphic Designer</a>
        """
        rows = extract_design_scramble_jobs(html, posted_at=1700000000)
        titles = " | ".join(r["title"] for r in rows)
        self.assertIn("LEGO", titles)
        self.assertIn("Lovable", titles)
        self.assertNotIn("Roblox", titles)
        self.assertNotIn("Moose", titles)
        self.assertNotIn("Graphic Designer", titles)

    def test_list_posts(self):
        home = """
        <a href="/p/76-lego">#76</a>
        <a href="/p/75-toys">#75</a>
        <a href="/about">nope</a>
        """
        posts = list_design_scramble_posts(home, limit=2)
        self.assertEqual(len(posts), 2)
        self.assertTrue(posts[0].endswith("/p/76-lego"))

    def test_list_sitemap_archive(self):
        xml = """
        <urlset>
          <url><loc>https://design-scramble.beehiiv.com/p/76-lego</loc></url>
          <url><loc>https://design-scramble.beehiiv.com/</loc></url>
          <url><loc>https://design-scramble.beehiiv.com/p/11-jobs-at-paypal</loc></url>
          <url><loc>https://design-scramble.beehiiv.com/p/76-lego</loc></url>
        </urlset>
        """
        posts = list_design_scramble_sitemap(xml)
        self.assertEqual(len(posts), 2)
        self.assertTrue(any(p.endswith("/p/76-lego") for p in posts))
        limited = list_design_scramble_sitemap(xml, limit=1)
        self.assertEqual(len(limited), 1)


if __name__ == "__main__":
    unittest.main()
