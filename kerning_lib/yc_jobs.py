"""Y Combinator Work at a Startup — design roles (Europe / remote-eligible).

Listings are embedded as Inertia `data-page` JSON on
https://www.ycombinator.com/jobs/role/designer (and /remote).
"""

from __future__ import annotations

import html as html_lib
import json
import re
import sys
import time

from kerning_fetch import HTTP, UA
from kerning_lib.ats import europe_location
from kerning_lib.jobs import design_title
from kerning_lib.social_jobs import parse_job_url

YC_ORIGIN = "https://www.ycombinator.com"
DESIGNER_URLS = (
    YC_ORIGIN + "/jobs/role/designer",
    YC_ORIGIN + "/jobs/role/designer/remote",
)

_DATA_PAGE = re.compile(r'data-page="([^"]+)"')


def _absolute_url(path_or_url):
    url = (path_or_url or "").strip()
    if not url:
        return ""
    if url.startswith("http"):
        return url
    if url.startswith("/"):
        return YC_ORIGIN + url
    return YC_ORIGIN + "/" + url


def parse_yc_jobs_html(html):
    """Return raw jobPostings list from an Inertia jobs page."""
    m = _DATA_PAGE.search(html or "")
    if not m:
        return []
    try:
        payload = json.loads(html_lib.unescape(m.group(1)))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    props = payload.get("props") if isinstance(payload, dict) else None
    if not isinstance(props, dict):
        return []
    posts = props.get("jobPostings")
    if not isinstance(posts, list):
        return []
    return [p for p in posts if isinstance(p, dict)]


def job_to_row(raw):
    if not isinstance(raw, dict):
        return None
    title = (raw.get("title") or "").strip()
    if not title:
        return None
    role = (raw.get("prettyRole") or raw.get("role") or "").strip().lower()
    if not design_title(title) and role not in ("design", "designer"):
        return None
    location = (raw.get("location") or "").strip()
    if not europe_location(location):
        return None
    job_id = raw.get("id")
    if job_id is None or job_id == "":
        return None
    url = _absolute_url(raw.get("url") or "")
    if not url.startswith("http"):
        return None
    company = (raw.get("companyName") or "").strip()
    posted_at = time.time()
    yc_id = "yc:%s" % job_id

    item = parse_job_url(url, title_hint=title, posted_at=posted_at)
    if item:
        item["title"] = title[:180]
        if company:
            item["company"] = company[:120]
        if location:
            item["location"] = location[:160]
        return item

    return {
        "id": yc_id,
        "title": title[:180],
        "company": company[:120],
        "location": location[:160],
        "url": url,
        "source": "yc",
        "posted_at": float(posted_at),
    }


def fetch_yc_designer():
    """Fetch Europe / remote-eligible design roles from YC job boards."""
    raw, seen_ids = [], set()
    for url in DESIGNER_URLS:
        try:
            r = HTTP.get(
                url,
                timeout=60,
                headers={"User-Agent": UA, "Accept": "text/html"},
            )
            r.raise_for_status()
            page = parse_yc_jobs_html(r.text)
        except Exception as e:
            print("yc jobs %s failed (%s)" % (url, e), file=sys.stderr)
            continue
        for post in page:
            pid = post.get("id")
            if pid is None or pid in seen_ids:
                continue
            seen_ids.add(pid)
            raw.append(post)

    rows, seen = [], set()
    for job in raw:
        item = job_to_row(job)
        if not item or item["id"] in seen:
            continue
        seen.add(item["id"])
        rows.append(item)
    print(
        "jobs yc: %s europe/remote design of %s listed"
        % (len(rows), len(raw)),
        file=sys.stderr,
    )
    return rows
