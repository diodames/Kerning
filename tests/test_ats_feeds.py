"""Parsers for career-site platforms added from the sources sheet."""

import unittest

from kerning_lib.ats import (
    _personio_jobs,
    _recruitee_jobs,
    _smartrecruiters_jobs,
    _teamtailor_jobs,
    _workable_jobs,
)


PERSONIO = """<?xml version="1.0"?>
<workzag-jobs>
  <position>
    <id>2919755</id>
    <subcompany>Personio SE</subcompany>
    <office>London</office>
    <name>Product Designer (Senior/Staff)</name>
    <createdAt>2026-12-09T10:48:58+00:00</createdAt>
    <applyUrl>https://personio.jobs.personio.de/job/2919755</applyUrl>
  </position>
  <position>
    <id>9</id>
    <office>New York</office>
    <name>Product Designer</name>
    <applyUrl>https://personio.jobs.personio.de/job/9</applyUrl>
  </position>
  <position>
    <id>8</id>
    <office>Munich</office>
    <name>Account Manager</name>
    <applyUrl>https://personio.jobs.personio.de/job/8</applyUrl>
  </position>
</workzag-jobs>
"""

TEAMTAILOR = """<?xml version="1.0"?>
<rss version="2.0" xmlns:tt="https://teamtailor.com/locations">
  <channel>
    <title>Appsfactory</title>
    <item>
      <title>Lead UI Designer</title>
      <link>https://appsfactory.teamtailor.com/jobs/8709276-lead-ui-designer</link>
      <pubDate>Mon, 14 Dec 2026 13:57:02 +0100</pubDate>
      <tt:locations>
        <tt:location><tt:city>Stockholm</tt:city><tt:country>Sweden</tt:country></tt:location>
      </tt:locations>
    </item>
    <item>
      <title>Product Designer</title>
      <link>https://appsfactory.teamtailor.com/jobs/1-us</link>
      <pubDate>Mon, 14 Dec 2026 13:57:02 +0100</pubDate>
      <tt:locations>
        <tt:location><tt:city>New York</tt:city><tt:country>United States</tt:country></tt:location>
      </tt:locations>
    </item>
  </channel>
</rss>
"""


class CareerPlatformTests(unittest.TestCase):
    def test_workable_europe_design(self):
        rows = _workable_jobs("european-dynamics", {
            "name": "EUROPEAN DYNAMICS",
            "jobs": [
                {
                    "title": "Product Designer",
                    "shortcode": "abc123",
                    "city": "Athens",
                    "country": "Greece",
                    "url": "https://apply.workable.com/j/ABC123",
                    "published_on": "2026-12-03",
                },
                {
                    "title": "Product Designer",
                    "shortcode": "us1",
                    "city": "New York",
                    "country": "United States",
                    "url": "https://apply.workable.com/j/US1",
                },
                {
                    "title": "Backend Engineer",
                    "shortcode": "eng",
                    "city": "Athens",
                    "country": "Greece",
                    "url": "https://apply.workable.com/j/ENG",
                },
            ],
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "workable:ABC123")
        self.assertEqual(rows[0]["company"], "EUROPEAN DYNAMICS")
        self.assertIn("Athens", rows[0]["location"])

    def test_personio_and_teamtailor(self):
        personio = _personio_jobs("personio", PERSONIO)
        self.assertEqual(len(personio), 1)
        self.assertEqual(personio[0]["id"], "personio:personio:2919755")
        self.assertEqual(personio[0]["company"], "Personio SE")
        self.assertEqual(personio[0]["location"], "London")

        team = _teamtailor_jobs("appsfactory", TEAMTAILOR)
        self.assertEqual(len(team), 1)
        self.assertEqual(team[0]["id"], "teamtailor:appsfactory:8709276")
        self.assertEqual(team[0]["company"], "Appsfactory")
        self.assertIn("Stockholm", team[0]["location"])

    def test_recruitee_and_smartrecruiters(self):
        offers = _recruitee_jobs("bunq", {"offers": [
            {
                "title": "Product Designer",
                "slug": "product-designer-paris",
                "location": "Paris, France",
                "careers_url": "https://careers.bunq.com/o/product-designer-paris",
                "published_at": "2026-12-15 10:26:39 UTC",
            },
            {
                "title": "Product Designer",
                "slug": "product-designer-mexico",
                "location": "Mexico City, Mexico",
                "careers_url": "https://careers.bunq.com/o/product-designer-mexico",
            },
            {
                "title": "Branch Manager",
                "slug": "branch-manager",
                "location": "Amsterdam, Netherlands",
            },
        ]})
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0]["id"], "recruitee:bunq:product-designer-paris")

        sr = _smartrecruiters_jobs("Ubisoft2", {"content": [
            {
                "id": "744000167825531",
                "name": "Product Designer",
                "company": {"name": "Ubisoft"},
                "location": {"fullLocation": "Kyiv, Ukraine"},
                "releasedDate": "2026-12-18T08:39:10.145Z",
            },
            {
                "id": "2",
                "name": "Security Specialist",
                "company": {"name": "Ubisoft"},
                "location": {"fullLocation": "Paris, France"},
            },
            {
                "id": "3",
                "name": "Product Designer",
                "company": {"name": "Ubisoft"},
                "location": {"fullLocation": "Montreal, Canada"},
            },
        ]})
        self.assertEqual(len(sr), 1)
        self.assertEqual(sr[0]["id"], "smartrecruiters:ubisoft2:744000167825531")
        self.assertEqual(sr[0]["company"], "Ubisoft")
        self.assertTrue(sr[0]["url"].endswith("/Ubisoft2/744000167825531"))


if __name__ == "__main__":
    unittest.main()
