"""Parsers for Getro, Dribbble, UI/UX Jobs Board, and WeLoveProduct."""

import json
import unittest
from email.utils import formatdate

from kerning_lib.sheet_sources import (
    parse_dribbble_rss,
    parse_getro,
    parse_uiux_jobs,
    parse_welove,
)


def _getro_html(jobs):
    payload = {
        "props": {
            "pageProps": {
                "initialState": {"jobs": {"found": jobs, "total": len(jobs)}}
            }
        }
    }
    return (
        '<script id="__NEXT_DATA__" type="application/json">%s</script>'
        % json.dumps(payload)
    )


DRIBBBLE = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
  <title>Codeway is hiring for a position of Product Designer (Mobile Apps) in Barcelona, Spain</title>
  <link>https://dribbble.com/jobs/310307-Product-Designer-Mobile-Apps?source=feed</link>
  <pubDate>{fresh}</pubDate>
</item>
<item>
  <title>Superark is hiring for a position of Brand &amp; Performance Designer in Remote</title>
  <link>https://dribbble.com/jobs/312320-Brand-Performance-Designer</link>
  <pubDate>{fresh}</pubDate>
</item>
<item>
  <title>Highbeam is hiring for a position of Brand Designer in New York City, NY</title>
  <link>https://dribbble.com/jobs/312221-Brand-Designer</link>
  <pubDate>{fresh}</pubDate>
</item>
<item>
  <title>Old Co is hiring for a position of Product Designer in Berlin, Germany</title>
  <link>https://dribbble.com/jobs/1-old</link>
  <pubDate>{old}</pubDate>
</item>
</channel></rss>
"""

UIUX = """
<h3><a href="/job/1749826-remote-europe-product-design-manager">
<span class="text-xl"><span>Pennylane<span class="text-base text-faint ml-1">is hiring</span></span></span>
<span class="line-clamp-2 text-2xl text-accent font-bold">Product Design Manager</span>
</a></h3>
<h3><a href="/job/9-remote-europe-writer">
<span><span>Nope<span class="text-base text-faint ml-1">is hiring</span></span></span>
<span class="font-bold">Content Writer</span>
</a></h3>
"""

WELOVE = """
<script type="application/ld+json">[{"@type":"CollectionPage","mainEntity":{"@type":"ItemList","itemListElement":[
  {"@type":"ListItem","name":"Staff Product Designer","url":"https://weloveproduct.co/jobs/staff-product-designer-natter-8ca3u0"},
  {"@type":"ListItem","name":"Content Writer","url":"https://weloveproduct.co/jobs/content-writer-duna-jwowu2"},
  {"@type":"ListItem","name":"Senior Design Engineer","url":"https://weloveproduct.co/jobs/senior-design-engineer-enode-v761c8"}
]}}]</script>
"""


class SheetSourceTests(unittest.TestCase):
    def test_getro_keeps_europe_design_and_dedupes_utm(self):
        html = _getro_html([
            {
                "id": 1,
                "title": "Senior Brand Designer, Web",
                "url": "https://jobs.ashbyhq.com/synthesia/02f7ad9c-a596-4fd0-91e3-e08b2b7cf5c8?utm_source=careers_page",
                "organization": {"name": "Synthesia"},
                "locationDetails": [{"name": "London, UK"}],
                "searchableLocations": ["London, UK", "Europe"],
                "createdAt": 1794055355,
            },
            {
                "id": 1,
                "title": "Senior Brand Designer, Web",
                "url": "https://jobs.ashbyhq.com/synthesia/02f7ad9c-a596-4fd0-91e3-e08b2b7cf5c8",
                "organization": {"name": "Synthesia"},
                "locationDetails": [{"name": "London, UK"}],
                "searchableLocations": ["Europe"],
                "createdAt": 1794055355,
            },
            {
                "id": 2,
                "title": "Content Creator",
                "url": "https://quix.io/careers/content-creator/",
                "organization": {"name": "Quix"},
                "locationDetails": [{"name": "London, UK"}],
                "createdAt": 1794055355,
            },
            {
                "id": 3,
                "title": "Product Designer",
                "url": "https://example.com/jobs/pd",
                "organization": {"name": "US Co"},
                "locationDetails": [{"name": "New York"}],
                "searchableLocations": ["United States"],
                "createdAt": 1794055355,
            },
        ])
        rows = parse_getro(html)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company"], "Synthesia")
        self.assertEqual(
            rows[0]["id"],
            "ashby:synthesia:02f7ad9c-a596-4fd0-91e3-e08b2b7cf5c8",
        )
        self.assertNotIn("utm_source", rows[0]["url"])
        self.assertIn("London", rows[0]["location"])

    def test_dribbble_europe_only_and_fresh(self):
        now = 1_766_000_000
        xml = DRIBBBLE.format(
            fresh=formatdate(now - 86400, usegmt=True),
            old=formatdate(now - 100 * 86400, usegmt=True),
        )
        rows = parse_dribbble_rss(xml, now=now)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company"], "Codeway")
        self.assertIn("Barcelona", rows[0]["location"])
        self.assertNotIn("source=feed", rows[0]["url"])

    def test_uiux_remote_europe_cards(self):
        rows = parse_uiux_jobs(UIUX)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company"], "Pennylane")
        self.assertEqual(rows[0]["title"], "Product Design Manager")
        self.assertEqual(rows[0]["location"], "Remote, Europe")
        self.assertTrue(rows[0]["url"].endswith("/job/1749826-remote-europe-product-design-manager"))

    def test_welove_design_titles_and_company_from_slug(self):
        rows = parse_welove(WELOVE)
        self.assertEqual(len(rows), 2)
        by_title = {r["title"]: r for r in rows}
        self.assertEqual(by_title["Staff Product Designer"]["company"], "Natter")
        self.assertEqual(by_title["Senior Design Engineer"]["company"], "Enode")
        self.assertEqual(by_title["Staff Product Designer"]["location"], "Remote, Europe")


if __name__ == "__main__":
    unittest.main()
