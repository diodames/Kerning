"""startups.gallery/jobs — Europe / remote design filter."""

import unittest

from kerning_lib.startupsgallery import job_to_row, parse_startupsgallery_jobs


_FIXTURE = """
<html><body>
<a data-framer-name="Job Row" href="https://jobs.ashbyhq.com/acme/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" target="_blank" rel="nofollow">
  <h2>Senior Product Designer</h2>
  <p>Acme Berlin</p>
  <p>Berlin, Germany</p>
  <p>Berlin, Germany</p>
  <time datetime="2026-12-10T00:00:00.000Z">Dec 10, 2026</time>
</a>
<a data-framer-name="Job Row" href="https://job-boards.greenhouse.io/engine/jobs/1" target="_blank" rel="nofollow">
  <h2>Product Designer</h2>
  <p>Engine</p>
  <p>Remote - US</p>
  <p>Remote - US</p>
</a>
<a data-framer-name="Job Row" href="https://jobs.ashbyhq.com/nooks/bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee" target="_blank" rel="nofollow">
  <h2>Member of Technical Staff</h2>
  <p>Nooks</p>
  <p>San Francisco</p>
</a>
<a data-framer-name="Job Row" href="https://jobs.ashbyhq.com/eu/cccccccc-bbbb-cccc-dddd-eeeeeeeeeeee" target="_blank" rel="nofollow">
  <h2>UX Designer</h2>
  <p>EU Co</p>
  <p>Remote</p>
  <p>Remote</p>
</a>
</body></html>
"""


class StartupsGalleryTests(unittest.TestCase):
    def test_parse_and_filter(self):
        raw = parse_startupsgallery_jobs(_FIXTURE)
        self.assertEqual(len(raw), 4)
        kept = [job_to_row(j) for j in raw]
        kept = [k for k in kept if k]
        self.assertEqual(len(kept), 2)
        titles = sorted(k["title"] for k in kept)
        self.assertEqual(titles, ["Senior Product Designer", "UX Designer"])
        locs = {k["location"] for k in kept}
        self.assertIn("Berlin, Germany", locs)
        self.assertIn("Remote", locs)


if __name__ == "__main__":
    unittest.main()
