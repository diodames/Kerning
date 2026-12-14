"""Parsers for P1 structured job boards."""

import unittest

from kerning_lib.board_feeds import (
    parse_arbeitnow_jobs,
    parse_dou_rss,
    parse_himalayas_jobs,
    parse_jobicy_jobs,
    parse_jobtech_hits,
    parse_justjoin_jobs,
    parse_wwr_rss,
)


WWR_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item>
  <title>Acme: Senior Product Designer</title>
  <link>https://weworkremotely.com/remote-jobs/acme-senior-product-designer?utm_source=rss</link>
  <region>EMEA Only</region>
  <country></country>
  <category>Design</category>
  <pubDate>Mon, 14 Dec 2026 00:40:08 +0000</pubDate>
  <guid>https://weworkremotely.com/remote-jobs/acme-senior-product-designer</guid>
</item>
<item>
  <title>US Co: Graphic Designer</title>
  <link>https://weworkremotely.com/remote-jobs/us-co-graphic-designer</link>
  <region>Anywhere in the World</region>
  <country>🇺🇸 United States of America</country>
  <category>Design</category>
  <pubDate>Mon, 14 Dec 2026 00:40:08 +0000</pubDate>
  <guid>https://weworkremotely.com/remote-jobs/us-co-graphic-designer</guid>
</item>
</channel></rss>
"""

DOU_XML = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
<item>
  <title>Product Designer в Duo, $3000</title>
  <link>https://jobs.dou.ua/companies/duo/vacancies/123/?utm_source=jobsrss</link>
  <pubDate>Mon, 14 Dec 2026 11:28:10 +0200</pubDate>
  <guid>https://jobs.dou.ua/companies/duo/vacancies/123/?1</guid>
</item>
</channel></rss>
"""


class BoardFeedTests(unittest.TestCase):
    def test_wwr_keeps_emea_drops_us_home(self):
        rows = parse_wwr_rss(WWR_XML)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company"], "Acme")
        self.assertIn("Product Designer", rows[0]["title"])
        self.assertTrue(rows[0]["url"].startswith("https://weworkremotely.com/"))
        self.assertNotIn("utm_source", rows[0]["url"])

    def test_himalayas_europe_filter(self):
        payload = {
            "jobs": [
                {
                    "title": "Product Designer",
                    "companyName": "Eraneos",
                    "locationRestrictions": ["Germany"],
                    "applicationLink": "https://himalayas.app/companies/eraneos/jobs/pd",
                    "guid": "https://himalayas.app/companies/eraneos/jobs/pd",
                    "pubDate": 1797178271,
                },
                {
                    "title": "Product Designer",
                    "companyName": "US Co",
                    "locationRestrictions": ["United States"],
                    "applicationLink": "https://himalayas.app/companies/us/jobs/pd",
                    "guid": "https://himalayas.app/companies/us/jobs/pd",
                    "pubDate": 1797178271,
                },
            ]
        }
        rows = parse_himalayas_jobs(payload)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company"], "Eraneos")

    def test_jobicy_and_arbeitnow(self):
        jobicy = parse_jobicy_jobs({
            "jobs": [{
                "id": 1,
                "jobTitle": "Brand Designer",
                "companyName": "Solidgate",
                "jobGeo": "Poland, Ukraine",
                "url": "https://jobicy.com/jobs/1-brand-designer",
                "pubDate": "2026-12-13T10:37:19+00:00",
            }]
        })
        self.assertEqual(len(jobicy), 1)
        self.assertEqual(jobicy[0]["id"], "jobicy:1")

        arbeit = parse_arbeitnow_jobs({
            "data": [
                {
                    "title": "Lead Brand Designer",
                    "company_name": "Foo",
                    "location": "Berlin, Deutschland",
                    "url": "https://www.arbeitnow.com/jobs/companies/foo/lead-brand",
                    "slug": "lead-brand-berlin",
                    "created_at": 1797240728,
                    "remote": False,
                },
                {
                    "title": "Backend Engineer",
                    "company_name": "Foo",
                    "location": "Berlin",
                    "url": "https://www.arbeitnow.com/jobs/companies/foo/be",
                    "slug": "be",
                    "created_at": 1797240728,
                    "remote": False,
                },
            ]
        })
        self.assertEqual(len(arbeit), 1)
        self.assertTrue(arbeit[0]["id"].startswith("arbeitnow:"))

    def test_justjoin_dou_jobtech(self):
        jj = parse_justjoin_jobs({
            "data": [{
                "guid": "abc",
                "slug": "co-ux-warszawa",
                "title": "UI/UX Designer",
                "companyName": "Co",
                "city": "Warszawa",
                "workplaceType": "hybrid",
                "publishedAt": "2026-12-14T10:50:08Z",
            }]
        })
        self.assertEqual(len(jj), 1)
        self.assertEqual(jj[0]["url"], "https://justjoin.it/job-offer/co-ux-warszawa")

        dou = parse_dou_rss(DOU_XML)
        self.assertEqual(len(dou), 1)
        self.assertEqual(dou[0]["id"], "dou:123")

        jt = parse_jobtech_hits({
            "hits": [{
                "id": "31848310",
                "headline": "UX Designer",
                "employer": {"name": "Senna AB"},
                "workplace_address": {
                    "municipality": "Stockholm",
                    "country": "Sverige",
                },
                "webpage_url": "https://arbetsformedlingen.se/platsbanken/annonser/31848310",
                "publication_date": "2026-12-14T11:41:05",
            }]
        })
        self.assertEqual(len(jt), 1)
        self.assertEqual(jt[0]["company"], "Senna AB")


if __name__ == "__main__":
    unittest.main()
