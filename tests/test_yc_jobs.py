"""Y Combinator designer board — Europe / remote filter."""

import json
import unittest
from html import escape

from kerning_lib.yc_jobs import job_to_row, parse_yc_jobs_html


def _inertia_html(postings):
    page = {
        "component": "Jobs/Role",
        "props": {"jobPostings": postings},
        "url": "/jobs/role/designer",
    }
    return '<div data-page="%s"></div>' % escape(json.dumps(page), quote=True)


class YcJobsTests(unittest.TestCase):
    def test_keep_london_drop_us_remote(self):
        html = _inertia_html([
            {
                "id": 1,
                "title": "Design Engineer",
                "location": "London, England, GB",
                "url": "/companies/corgi/jobs/abc-design-engineer",
                "companyName": "Corgi",
                "role": "design",
                "prettyRole": "Design",
            },
            {
                "id": 2,
                "title": "Product Designer",
                "location": "Remote (US)",
                "url": "/companies/flux/jobs/xyz-product-designer",
                "companyName": "Flux",
                "role": "design",
                "prettyRole": "Design",
            },
            {
                "id": 3,
                "title": "Product Designer",
                "location": "San Francisco, CA, US",
                "url": "/companies/sfco/jobs/pd",
                "companyName": "SF Co",
                "role": "design",
                "prettyRole": "Design",
            },
            {
                "id": 4,
                "title": "Product Designer",
                "location": "Remote",
                "url": "/companies/eu/jobs/pd-remote",
                "companyName": "EU Remote",
                "role": "design",
                "prettyRole": "Design",
            },
        ])
        raw = parse_yc_jobs_html(html)
        self.assertEqual(len(raw), 4)
        kept = [job_to_row(j) for j in raw]
        kept = [k for k in kept if k]
        locs = sorted(k["location"] for k in kept)
        self.assertEqual(locs, ["London, England, GB", "Remote"])
        ids = {k["id"] for k in kept}
        self.assertTrue(any(i.startswith("yc:") or "corgi" in i or "eu" in i for i in ids))

    def test_drop_non_design_role(self):
        row = job_to_row({
            "id": 9,
            "title": "Account Executive",
            "location": "London",
            "url": "/companies/x/jobs/ae",
            "companyName": "X",
            "role": "sales",
            "prettyRole": "Sales",
        })
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
