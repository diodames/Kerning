"""LinkedIn Jobs row mapping — no Apify network calls."""

import time
import unittest

import kerning_fetch as kf


class LinkedInJobsTests(unittest.TestCase):
    def test_published_at_windows(self):
        self.assertEqual(kf._linkedin_published_at(1), "r86400")
        self.assertEqual(kf._linkedin_published_at(7), "r604800")
        self.assertEqual(kf._linkedin_published_at(30), "r2592000")

    def test_job_url_from_id(self):
        url = kf._linkedin_job_url({"jobId": "4477407942", "jobUrl": "https://it.linkedin.com/jobs/view/x-4477407942?trk=x"})
        self.assertEqual(url, "https://www.linkedin.com/jobs/view/4477407942")

    def test_row_shape(self):
        row = kf.linkedin_job_row({
            "jobId": "4477407942",
            "jobTitle": "Senior Product Designer, Merchant",
            "companyName": "Bolt",
            "location": "Tallinn, Harjumaa, Estonia",
            "publishedAt": "2026-12-12T00:00:00.000Z",
            "jobUrl": "https://ee.linkedin.com/jobs/view/senior-product-designer-4477407942?trk=public",
        })
        self.assertIsNotNone(row)
        self.assertEqual(row["source"], "linkedin")
        self.assertEqual(row["id"], "linkedin:4477407942")
        self.assertEqual(row["title"], "Senior Product Designer, Merchant")
        self.assertEqual(row["company"], "Bolt")
        self.assertEqual(row["location"], "Tallinn, Harjumaa, Estonia")
        self.assertEqual(row["url"], "https://www.linkedin.com/jobs/view/4477407942")
        self.assertGreater(row["posted_at"], 0)

    def test_skips_staffing_company(self):
        row = kf.linkedin_job_row({
            "jobId": "1",
            "jobTitle": "Product Designer",
            "companyName": "Acme Recruiting",
            "jobUrl": "https://www.linkedin.com/jobs/view/1",
        })
        self.assertIsNone(row)

    def test_skips_missing_title(self):
        self.assertIsNone(kf.linkedin_job_row({
            "jobId": "1",
            "companyName": "Bolt",
            "jobUrl": "https://www.linkedin.com/jobs/view/1",
        }))

    def test_relative_posted_time(self):
        before = time.time()
        ts = kf._linkedin_job_ts({"postedTime": "17 hours ago"})
        self.assertLess(ts, before)
        self.assertGreater(ts, before - 18 * 3600)


if __name__ == "__main__":
    unittest.main()
