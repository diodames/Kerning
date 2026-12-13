#!/usr/bin/env python3
"""Probe apply URLs through Kerning's job validator.

  python3 scripts/probe_job_urls.py
  python3 scripts/probe_job_urls.py https://example.com/jobs/1
"""

from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from kerning_lib.job_validate import check_job_url  # noqa: E402

# Known closed / live cases from Jobs-tab reports. LinkedIn fake ids must
# not classify as open (rate limits → unverified is fine).
GOLDEN = [
    (
        "plecto",
        "dead",
        "https://candidate.hr-manager.net/ApplicationInit.aspx"
        "?cid=3164&ProjectId=143589&DepartmentId=18956"
        "&MediaId=5&SkipAdvertisement=False",
    ),
    (
        "danske-oracle",
        "dead",
        "https://ejqi.fa.ocs.oraclecloud.eu/hcmUI/CandidateExperience/en/"
        "sites/CX_1001/jobs/preview/22773/",
    ),
    (
        "adyen-gh-live",
        "ok",
        "https://job-boards.greenhouse.io/adyen/jobs/8045285",
    ),
    (
        "linkedin-fake",
        ("unverified", "dead"),
        "https://www.linkedin.com/jobs/view/111111111111",
    ),
    (
        "uk-gov-closed",
        "dead",
        "https://www.civilservicejobs.service.gov.uk/csr/index.cgi?SID="
        "b3duZXI9NTA3MDAwMCZwYWdlYWN0aW9uPXZpZXd2YWNieWpvYmxpc3Qmam9ibGlzdF92aWV3X3ZhYz0xOTM5OTUx"
        "JnNlYXJjaHBhZ2U9MSZvd25lcnR5cGU9ZmFpciZ1c2Vyc2VhcmNoY29udGV4dD0xMTg4NDM1MDkmc2VhcmNoc29ydD1zY29yZSZwYWdlY2xhc3M9Sm9icyZyZXFzaWc9MTczOTY5MjMyNy00ZDE5YmJlMTVlNjI4OWU3NjU0NGJlYjJjYmRmNzU3Mzc4MzBjOWM5",
    ),
]


def _ok(expected, verdict):
    if isinstance(expected, tuple):
        return verdict in expected
    return verdict == expected


def main(argv):
    extra = [a for a in argv[1:] if a.startswith("http")]
    failed = 0

    print("golden")
    for name, expected, url in GOLDEN:
        verdict = check_job_url(url)
        want = expected if isinstance(expected, str) else "|".join(expected)
        mark = "ok" if _ok(expected, verdict) else "FAIL"
        if mark == "FAIL":
            failed += 1
        print("  %s  %s  want=%s  got=%s" % (mark, name, want, verdict))
        print("    %s" % url)

    if extra:
        print("cli")
        for url in extra:
            print("  %s  %s" % (check_job_url(url), url))

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
