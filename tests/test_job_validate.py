"""Job URL validation: dead vs unverified vs keep."""

import unittest
from datetime import datetime, timezone

from unittest.mock import patch

from kerning_lib.job_validate import (
    apply_verdicts,
    classify_response,
    drop_dead_urls,
    is_denylisted,
    needs_url_check,
    remember_dead,
    _check_civilservice,
    _check_linkedin,
)
from kerning_lib.jobs import empty_jobs, upsert_jobs


class JobValidateTests(unittest.TestCase):
    def test_needs_url_check(self):
        # Greenhouse/Lever discovered via newsletters must be checked too.
        self.assertTrue(needs_url_check({
            "id": "greenhouse:x:1", "source": "greenhouse",
            "url": "https://boards.greenhouse.io/x/jobs/1",
        }))
        self.assertTrue(needs_url_check({
            "id": "designscramble:abc", "source": "designscramble",
            "url": "https://careers.example.com/job/1",
        }))
        self.assertFalse(needs_url_check({
            "id": "startupjobs:1", "source": "startupjobs",
            "url": "https://www.startupjobs.cz/nabidka/1/x",
        }))
        self.assertFalse(needs_url_check({
            "id": "x", "source": "designscramble", "url": "/relative",
        }))

    def test_classify_response(self):
        self.assertEqual(classify_response(404), "dead")
        self.assertEqual(classify_response(410), "dead")
        self.assertEqual(classify_response(403), "unverified")
        self.assertEqual(classify_response(429), "unverified")
        self.assertEqual(classify_response(200, "Apply now for this role"), "ok")
        self.assertEqual(
            classify_response(200, "Sorry, this job is no longer available"),
            "dead",
        )
        self.assertEqual(
            classify_response(
                200, "ok", final_url="https://x.emply.com/job-not-found/lead"
            ),
            "dead",
        )
        self.assertEqual(
            classify_response(
                200, "ok", final_url="https://enter.ecco.com/error404"
            ),
            "dead",
        )
        self.assertEqual(
            classify_response(
                200,
                "The job posting you're looking for might have closed, "
                "or it has been removed. Apply now",
            ),
            "dead",
        )
        self.assertEqual(
            classify_response(200, "Info The position is not online."),
            "dead",
        )
        self.assertEqual(
            classify_response(
                200,
                "<h1>Cannot view job</h1> This job has closed or been withdrawn",
            ),
            "dead",
        )
        self.assertEqual(
            classify_response(200, "Your search matched no jobs."),
            "dead",
        )
        self.assertEqual(
            classify_response(200, "Just a moment... cf-browser-verification"),
            "unverified",
        )
        self.assertEqual(
            classify_response(200, "<title>Quick Check Needed</title>"),
            "unverified",
        )
        self.assertEqual(
            classify_response(
                200,
                "<title>Join Our Team! | Careers | Mattel, Inc.</title>",
                final_url="https://corporate.mattel.com/careers",
                orig_url=(
                    "https://jobs.mattel.com/en/job/warsaw/"
                    "lead-consumer-product-designer-emea/2015/81001314864"
                ),
            ),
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
        store, removed = drop_dead_urls(store, ["designscramble:dead"])
        self.assertEqual(len(removed), 1)
        self.assertEqual(removed[0]["id"], "designscramble:dead")
        self.assertEqual([it["id"] for it in store["items"]], ["designscramble:live"])

    def test_denylist_blocks_reupsert(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        url = "https://careers.chaos.com/o/gone"
        store = empty_jobs()
        store["dead_urls"] = remember_dead({}, [url], now=now)
        self.assertTrue(is_denylisted(url, store["dead_urls"]))
        store, ins, _ = upsert_jobs(store, [{
            "id": "designscramble:dead",
            "title": "Product Designer",
            "company": "Chaos",
            "location": "Denmark",
            "url": url,
            "source": "designscramble",
            "posted_at": now.timestamp(),
        }], now=now)
        self.assertEqual(ins, 0)
        self.assertEqual(store["items"], [])

    def test_apply_verdicts_sets_unverified(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        store, _, _ = upsert_jobs(empty_jobs(), [{
            "id": "designscramble:wall",
            "title": "Product Designer",
            "company": "Acme",
            "location": "Remote Europe",
            "url": "https://careers.example.com/jobs/1",
            "source": "designscramble",
            "posted_at": now.timestamp(),
        }], now=now)
        store, removed = apply_verdicts(store, {
            "designscramble:wall": ("unverified", "https://careers.example.com/jobs/1"),
        })
        self.assertEqual(removed, [])
        self.assertEqual(store["items"][0]["status"], "unverified")

    def test_linkedin_guest_live_is_ok(self):
        class Resp:
            def __init__(self, status, text=""):
                self.status_code = status
                self.text = text

        def fake_get(url, **_kwargs):
            if "jobs-guest" in url:
                return Resp(200, '<h2 class="top-card-layout__title">UX Designer</h2>')
            return Resp(429, "")

        with patch("kerning_lib.job_validate.HTTP.get", side_effect=fake_get):
            self.assertEqual(
                _check_linkedin("https://www.linkedin.com/jobs/view/4501737773"),
                "ok",
            )

    def test_linkedin_guest_429_falls_through_to_public_view(self):
        class Resp:
            def __init__(self, status, text=""):
                self.status_code = status
                self.text = text

        def fake_get(url, **_kwargs):
            if "jobs-guest" in url:
                return Resp(429, "<html>rate limit</html>")
            return Resp(200, '<div class="jobs-details">Lead Product Designer</div>')

        with patch("kerning_lib.job_validate.HTTP.get", side_effect=fake_get):
            self.assertEqual(
                _check_linkedin("https://www.linkedin.com/jobs/view/4501760818"),
                "ok",
            )

    def test_civilservice_closed_page_is_dead(self):
        class Resp:
            def __init__(self, status, text=""):
                self.status_code = status
                self.text = text
                self.url = "https://www.civilservicejobs.service.gov.uk/csr/index.cgi"

        html = "<h1>Cannot view job</h1> This job has closed or been withdrawn"
        with patch(
            "kerning_lib.job_validate.HTTP.get",
            return_value=Resp(200, html),
        ):
            self.assertEqual(
                _check_civilservice(
                    "https://www.civilservicejobs.service.gov.uk/csr/index.cgi?SID=abc"
                ),
                "dead",
            )

    def test_civilservice_bot_wall_then_closed_page_is_dead(self):
        import hashlib

        class Resp:
            def __init__(self, status, text="", payload=None):
                self.status_code = status
                self.text = text
                self.url = "https://www.civilservicejobs.service.gov.uk/csr/index.cgi"
                self._payload = payload

            def json(self):
                return self._payload

        salt = "s"
        number = 2
        challenge = hashlib.sha512((salt + str(number)).encode()).hexdigest()
        wall = (
            '<input type="hidden" name="originalRequestToken" value="tok"> '
            "Quick Check Needed"
        )
        closed = "Cannot view job. This job has closed or been withdrawn"

        def fake_get(url, **_kwargs):
            if "ProtectCaptcha" in url:
                return Resp(200, "", {
                    "algorithm": "SHA-512",
                    "challenge": challenge,
                    "maxnumber": 5,
                    "salt": salt,
                    "signature": "sig",
                })
            return Resp(200, wall)

        with patch("kerning_lib.job_validate.HTTP.get", side_effect=fake_get), \
                patch(
                    "kerning_lib.job_validate.HTTP.post",
                    return_value=Resp(200, closed),
                ):
            self.assertEqual(
                _check_civilservice(
                    "https://www.civilservicejobs.service.gov.uk/csr/index.cgi?SID=abc"
                ),
                "dead",
            )

    def test_civilservice_open_advert_stays_open(self):
        class Resp:
            def __init__(self, status, text=""):
                self.status_code = status
                self.text = text
                self.url = "https://www.civilservicejobs.service.gov.uk/csr/jobs.cgi"

        html = "<h1>Content Designer</h1> Job description. Apply now for this role."
        with patch(
            "kerning_lib.job_validate.HTTP.get",
            return_value=Resp(200, html),
        ):
            self.assertEqual(
                _check_civilservice(
                    "https://www.civilservicejobs.service.gov.uk/csr/jobs.cgi?jcode=1"
                ),
                "ok",
            )

    def test_civilservice_checker_ignores_other_hosts(self):
        self.assertIsNone(
            _check_civilservice("https://boards.greenhouse.io/acme/jobs/1")
        )

    def test_linkedin_missing_job_is_dead(self):
        class Resp:
            def __init__(self, status, text=""):
                self.status_code = status
                self.text = text

        with patch(
            "kerning_lib.job_validate.HTTP.get",
            return_value=Resp(404, ""),
        ):
            self.assertEqual(
                _check_linkedin("https://www.linkedin.com/jobs/view/111111111111"),
                "dead",
            )


if __name__ == "__main__":
    unittest.main()
