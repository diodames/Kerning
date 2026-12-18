"""startups.gallery/jobs — design roles that are Europe / remote-eligible.

The Framer board SSR embeds Job Row anchors with Greenhouse / Ashby / Lever
apply URLs (detail routes are not reliably fetchable).
"""

from __future__ import annotations

import hashlib
import re
import sys
import time
from datetime import datetime, timezone
from html import unescape

from kerning_fetch import HTTP, UA, canonical
from kerning_lib.ats import europe_location
from kerning_lib.jobs import design_title
from kerning_lib.social_jobs import parse_job_url

JOBS_URL = "https://startups.gallery/jobs"

_JOB_ROW = re.compile(
    r'<a[^>]*data-framer-name="Job Row"[^>]*href="(?P<href>https?://[^"]+)"[^>]*>',
    re.I,
)
_H2 = re.compile(r"<h2[^>]*>(?P<title>[^<]+)</h2>", re.I)
_P = re.compile(r"<p[^>]*>(?P<text>[^<]{1,120})</p>", re.I)
_TIME = re.compile(r'<time[^>]*datetime="(?P<dt>[^"]+)"', re.I)


def _parse_date(text):
    if not text:
        return time.time()
    text = str(text).strip().replace("+00:00", "Z")
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d",
    ):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return time.time()


def _stable_id(url):
    digest = hashlib.sha1(canonical(url).encode("utf-8")).hexdigest()[:12]
    return "startupsgallery:%s" % digest


def parse_startupsgallery_jobs(html):
    """Return raw job dicts from the /jobs Framer HTML."""
    html = html or ""
    out, seen = [], set()
    matches = list(_JOB_ROW.finditer(html))
    for i, m in enumerate(matches):
        url = unescape(m.group("href")).strip()
        if not url.startswith("http") or url in seen:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else min(len(html), m.end() + 6000)
        chunk = html[m.start():end]
        title_m = _H2.search(chunk)
        title = unescape(title_m.group("title")).strip() if title_m else ""
        paras = []
        for pm in _P.finditer(chunk[:5000]):
            text = unescape(pm.group("text")).strip()
            if text and text not in paras:
                paras.append(text)
        company = paras[0] if paras else ""
        location = ""
        for p in paras[1:]:
            if p and p != company:
                location = p
                break
        tm = _TIME.search(chunk)
        seen.add(url)
        out.append({
            "url": url,
            "title": title,
            "company": company,
            "location": location,
            "date": tm.group("dt") if tm else "",
        })
    return out


def job_to_row(raw):
    if not isinstance(raw, dict):
        return None
    title = (raw.get("title") or "").strip()
    if not title or not design_title(title):
        return None
    location = (raw.get("location") or "").strip()
    if not europe_location(location):
        return None
    url = (raw.get("url") or "").strip()
    if not url.startswith("http"):
        return None
    company = (raw.get("company") or "").strip()
    posted_at = _parse_date(raw.get("date"))
    sg_id = _stable_id(url)

    item = parse_job_url(url, title_hint=title, posted_at=posted_at)
    if item:
        item["title"] = title[:180]
        if company:
            item["company"] = company[:120]
        if location:
            item["location"] = location[:160]
        return item

    return {
        "id": sg_id,
        "title": title[:180],
        "company": company[:120],
        "location": location[:160],
        "url": url,
        "source": "startupsgallery",
        "posted_at": float(posted_at),
    }


def fetch_startupsgallery():
    """Fetch Europe / remote-eligible design roles from startups.gallery/jobs."""
    try:
        r = HTTP.get(
            JOBS_URL,
            timeout=60,
            headers={"User-Agent": UA, "Accept": "text/html"},
        )
        r.raise_for_status()
        html = r.text
    except Exception as e:
        print("startupsgallery page failed (%s)" % e, file=sys.stderr)
        return []

    raw = parse_startupsgallery_jobs(html)
    rows, seen = [], set()
    for job in raw:
        item = job_to_row(job)
        if not item or item["id"] in seen:
            continue
        seen.add(item["id"])
        rows.append(item)
    print(
        "jobs startupsgallery: %s europe/remote design of %s listed"
        % (len(rows), len(raw)),
        file=sys.stderr,
    )
    return rows
