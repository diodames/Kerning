"""Jobs store: upsert, prune, dedupe, empty API shape."""

import unittest
from datetime import datetime, timedelta, timezone

from kerning_lib import jobs as kj
from kerning_lib.ats import (
    _ashby_jobs,
    _greenhouse_jobs,
    _lever_jobs,
    europe_location,
    load_companies,
)
from kerning_lib.jobs import design_title


class JobsStoreTests(unittest.TestCase):
    def test_upsert_and_prune(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        store, ins, upd = kj.upsert_jobs(kj.empty_jobs(), [{
            "id": "greenhouse:figma:1",
            "title": "Product Designer",
            "company": "Figma",
            "location": "London",
            "url": "https://boards.greenhouse.io/figma/jobs/1",
            "source": "greenhouse",
            "posted_at": now.timestamp(),
        }], now=now)
        self.assertEqual(ins, 1)
        self.assertEqual(upd, 0)
        self.assertEqual(len(store["items"]), 1)

        store, ins, upd = kj.upsert_jobs(store, [{
            "id": "greenhouse:figma:1",
            "title": "Product Designer",
            "company": "Figma",
            "location": "London, UK",
            "url": "https://boards.greenhouse.io/figma/jobs/1",
            "source": "greenhouse",
            "posted_at": now.timestamp(),
        }], now=now)
        self.assertEqual(ins, 0)
        self.assertEqual(upd, 1)
        self.assertEqual(store["items"][0]["location"], "London, UK")

        store["items"][0]["last_seen"] = (
            now - timedelta(days=20)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        store, pruned = kj.prune_jobs(store, now=now, days=14)
        self.assertEqual(len(pruned), 1)
        self.assertEqual(pruned[0][0], "stale_prune")
        self.assertEqual(store["items"], [])

    def test_prune_old_posted_at(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        store, _, _ = kj.upsert_jobs(kj.empty_jobs(), [{
            "id": "greenhouse:figma:2",
            "title": "Product Designer",
            "company": "Figma",
            "location": "London",
            "url": "https://boards.greenhouse.io/figma/jobs/2",
            "source": "greenhouse",
            "posted_at": (now - timedelta(days=45)).timestamp(),
        }], now=now)
        self.assertEqual(store["items"], [])

        store, _, _ = kj.upsert_jobs(kj.empty_jobs(), [{
            "id": "greenhouse:figma:3",
            "title": "Product Designer",
            "company": "Figma",
            "location": "London",
            "url": "https://boards.greenhouse.io/figma/jobs/3",
            "source": "greenhouse",
            "posted_at": (now - timedelta(days=10)).timestamp(),
        }], now=now)
        store["items"][0]["posted_at"] = (now - timedelta(days=40)).timestamp()
        store, pruned = kj.prune_jobs(store, now=now)
        self.assertEqual(len(pruned), 1)
        self.assertEqual(pruned[0][0], "age_prune")
        self.assertEqual(store["items"], [])

    def test_is_new_job(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        fresh = {
            "first_seen": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        old = {
            "first_seen": (now - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self.assertTrue(kj.is_new_job(fresh, now=now))
        self.assertFalse(kj.is_new_job(old, now=now))

    def test_drop_absent_ats(self):
        store = {
            "items": [
                {
                    "id": "greenhouse:figma:1",
                    "title": "Product Designer",
                    "company": "Figma",
                    "location": "London",
                    "url": "https://example.com/1",
                    "source": "greenhouse",
                    "posted_at": 1,
                    "first_seen": "2026-12-01T00:00:00Z",
                    "last_seen": "2026-12-13T00:00:00Z",
                },
                {
                    "id": "linkedin:9",
                    "title": "UX Designer",
                    "company": "Bolt",
                    "location": "Tallinn",
                    "url": "https://www.linkedin.com/jobs/view/9",
                    "source": "linkedin",
                    "posted_at": 1,
                    "first_seen": "2026-12-01T00:00:00Z",
                    "last_seen": "2026-12-13T00:00:00Z",
                },
            ]
        }
        store, closed = kj.drop_absent_ats(
            store, ["greenhouse:figma:2"], board_prefixes={"greenhouse:figma"}
        )
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["id"], "greenhouse:figma:1")
        self.assertEqual([it["id"] for it in store["items"]], ["linkedin:9"])

        # Social-discovered boards we didn't query this run are kept.
        store = {
            "items": [{
                "id": "greenhouse:otherco:9",
                "title": "Product Designer",
                "company": "Otherco",
                "location": "",
                "url": "https://boards.greenhouse.io/otherco/jobs/9",
                "source": "greenhouse",
                "posted_at": 1,
                "first_seen": "2026-12-01T00:00:00Z",
                "last_seen": "2026-12-13T00:00:00Z",
            }]
        }
        store, closed = kj.drop_absent_ats(
            store, [], board_prefixes={"greenhouse:figma"}
        )
        self.assertEqual(closed, [])
        self.assertEqual(len(store["items"]), 1)

    def test_dedupe_linkedin_loses_to_ats(self):
        store = {
            "generated_at": "",
            "region": "europe",
            "items": [
                {
                    "id": "linkedin:1",
                    "title": "Senior Product Designer",
                    "company": "Bolt",
                    "location": "Tallinn",
                    "url": "https://www.linkedin.com/jobs/view/1",
                    "source": "linkedin",
                    "posted_at": 1,
                    "first_seen": "2026-12-01T00:00:00Z",
                    "last_seen": "2026-12-13T00:00:00Z",
                },
                {
                    "id": "ashby:bolt:abc",
                    "title": "Senior Product Designer",
                    "company": "Bolt",
                    "location": "Tallinn",
                    "url": "https://jobs.ashbyhq.com/bolt/abc",
                    "source": "ashby",
                    "posted_at": 2,
                    "first_seen": "2026-12-01T00:00:00Z",
                    "last_seen": "2026-12-13T00:00:00Z",
                },
            ],
        }
        store, dropped = kj.dedupe_linkedin_against_ats(store)
        self.assertEqual(len(dropped), 1)
        self.assertEqual(dropped[0]["id"], "linkedin:1")
        self.assertEqual([it["source"] for it in store["items"]], ["ashby"])

    def test_design_title_filter(self):
        self.assertTrue(design_title("Senior Product Designer"))
        self.assertTrue(design_title("UX Designer"))
        self.assertTrue(design_title("Brand Designer, Web"))
        self.assertTrue(design_title("UX Researcher"))
        self.assertTrue(design_title("UX & Market Researcher"))
        self.assertTrue(design_title("UX Market Researcher"))
        self.assertTrue(design_title("Market Researcher, UX"))
        self.assertFalse(design_title("Software Engineer"))
        self.assertFalse(design_title("Interior Designer"))
        self.assertFalse(design_title("Market Researcher"))


class AtsParseTests(unittest.TestCase):
    def test_load_companies_file(self):
        boards = load_companies()
        self.assertTrue(any(k == "greenhouse" and s == "figma" for k, s in boards))
        self.assertTrue(any(k == "ashby" and s == "linear" for k, s in boards))

    def test_europe_location(self):
        self.assertTrue(europe_location("London, United Kingdom"))
        self.assertTrue(europe_location("Remote"))
        self.assertTrue(europe_location("Madrid, Spain; Paris, France"))
        self.assertFalse(europe_location("New York, New York, USA"))
        self.assertFalse(europe_location("San Francisco Bay Area"))
        self.assertFalse(europe_location("Remote, United States"))
        self.assertFalse(europe_location("Remote - US"))
        self.assertFalse(europe_location("US Remote"))

    def test_greenhouse_parser(self):
        rows = _greenhouse_jobs("figma", {
            "jobs": [
                {
                    "id": 99,
                    "title": "Product Designer",
                    "absolute_url": "https://boards.greenhouse.io/figma/jobs/99",
                    "location": {"name": "London"},
                    "updated_at": "2026-12-12T00:00:00.000Z",
                },
                {
                    "id": 100,
                    "title": "Account Executive",
                    "absolute_url": "https://boards.greenhouse.io/figma/jobs/100",
                    "location": {"name": "NYC"},
                },
                {
                    "id": 101,
                    "title": "Product Designer",
                    "absolute_url": "https://boards.greenhouse.io/figma/jobs/101",
                    "location": {"name": "San Francisco, CA"},
                },
            ]
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "greenhouse:figma:99")
        self.assertEqual(rows[0]["source"], "greenhouse")

    def test_ashby_parser(self):
        rows = _ashby_jobs("linear", {
            "jobs": [{
                "id": "abc",
                "title": "Staff Product Designer",
                "location": "Europe",
                "jobUrl": "https://jobs.ashbyhq.com/linear/abc",
                "publishedAt": "2026-12-12T00:00:00.000Z",
            }]
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "ashby:linear:abc")

    def test_lever_parser(self):
        rows = _lever_jobs("palantir", [{
            "id": "xyz",
            "text": "Product Designer",
            "categories": {"location": "London, United Kingdom"},
            "hostedUrl": "https://jobs.lever.co/palantir/xyz",
            "createdAt": 1700000000000,
        }])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "lever:palantir:xyz")
        self.assertLess(rows[0]["posted_at"], 1e12)


class JobsApiShapeTests(unittest.TestCase):
    def test_normalize_rejects_junk(self):
        store = kj.normalize_jobs({
            "items": [
                {"id": "x", "title": "T", "url": "https://example.com"},
                {"title": "no id"},
                "bad",
            ]
        })
        self.assertEqual(len(store["items"]), 1)
        self.assertEqual(store["region"], "europe")


if __name__ == "__main__":
    unittest.main()
