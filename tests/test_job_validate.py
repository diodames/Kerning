"""Job URL validation: dead vs keep."""

import unittest

from kerning_lib.job_validate import (
    classify_response,
    drop_dead_urls,
    needs_url_check,
)
from kerning_lib.jobs import empty_jobs, upsert_jobs


class JobValidateTests(unittest.TestCase):
    def test_needs_url_check(self):
        self.assertFalse(needs_url_check({
            "id": "greenhouse:x:1", "source": "greenhouse",
            "url": "https://boards.greenhouse.io/x/jobs/1",
        }))
        self.assertTrue(needs_url_check({
            "id": "designscramble:abc", "source": "designscramble",
            "url": "https://careers.example.com/job/1",
        }))
        self.assertFalse(needs_url_check({
            "id": "x", "source": "designscramble", "url": "/relative",
        }))

    def test_classify_response(self):
        self.assertEqual(classify_response(404), "dead")
        self.assertEqual(classify_response(410), "dead")
        self.assertEqual(classify_response(403), "ok")
        self.assertEqual(classify_response(200, "Apply now for this role"), "ok")
        self.assertEqual(
            classify_response(200, "Sorry, this job is no longer available"),
            "dead",
        )
        # Closed phrase but still looks like an open posting → keep
        self.assertEqual(
            classify_response(
                200,
                "Job description. Apply now. (FAQ: what if a job is closed?)",
            ),
            "ok",
        )

    def test_drop_dead_urls(self):
        from datetime import datetime, timezone

        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        store, _, _ = upsert_jobs(empty_jobs(), [
            {
                "id": "designscramble:dead",
                "title": "Product Designer",
                "company": "Chaos",
                "location": "Denmark",
                "url": "https://careers.chaos.com/o/gone",
                "source": "designscramble",
                "posted_at": now.timestamp(),
            },
            {
                "id": "designscramble:live",
                "title": "UX Designer",
                "company": "Acme",
                "location": "Denmark",
                "url": "https://example.com/jobs/1",
                "source": "designscramble",
                "posted_at": now.timestamp(),
            },
        ], now=now)
        store, n = drop_dead_urls(store, ["designscramble:dead"])
        self.assertEqual(n, 1)
        self.assertEqual([it["id"] for it in store["items"]], ["designscramble:live"])


if __name__ == "__main__":
    unittest.main()
