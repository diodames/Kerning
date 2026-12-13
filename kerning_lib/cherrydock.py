"""Cherrydock (cherrydock.com/jobs) — Europe design roles from the public board.

Jobs are embedded in the Next.js payload as an `allJobs` array. Markets are
Lisbon / Berlin (Europe); we keep design specializations and design titles.
"""

from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timezone

from kerning_fetch import HTTP, UA
from kerning_lib.jobs import design_title
from kerning_lib.social_jobs import parse_job_url

JOBS_URL = "https://cherrydock.com/jobs"

_DESIGN_SPEC = frozenset({
    "product", "brand", "research", "systems", "service", "content", "motion",
})

# Escaped flight JSON (\"…\") — field order matches the live payload.
_JOB_REC = re.compile(
    r'\{\\"id\\":(?P<id>\d+),'
    r'\\"title\\":\\"(?P<title>[^\\"]+)\\",'
    r'\\"company\\":\\"(?P<company>[^\\"]+)\\",'
    r'\\"location\\":\\"(?P<location>[^\\"]*)\\",'
    r'\\"market\\":\\"(?P<market>[^\\"]*)\\",'
    r'\\"url\\":\\"(?P<url>[^\\"]+)\\",'
    r'\\"short_code\\":\\"(?P<code>[^\\"]+)\\",'
    r'\\"submitted_on\\":\\"(?P<submitted>[^\\"]+)\\",'
    r'\\"is_active\\":(?P<active>true|false),'
    r'\\"seniority\\":(?:null|\\"(?P<seniority>[^\\"]*)\\"),'
    r'\\"specialization\\":\\"(?P<spec>[^\\"]*)\\"'
)


def _parse_date(text):
    if not text:
        return time.time()
    text = str(text).strip()
    # 2026-12-10T10:41:08.476+00:00
    text = text.replace("+00:00", "Z")
    if text.endswith("Z") and "." in text:
        try:
            dt = datetime.strptime(text.split(".")[0] + "Z", "%Y-%m-%dT%H:%M:%SZ")
            return dt.replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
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


def _decode_url(url):
    return (
        (url or "")
        .replace("\\u0026", "&")
        .replace("\\/", "/")
        .strip()
    )


def parse_jobs_html(html):
    """Return raw job dicts from the /jobs page HTML."""
    out, seen = [], set()
    for m in _JOB_REC.finditer(html or ""):
        job_id = m.group("id")
        if job_id in seen:
            continue
        seen.add(job_id)
        out.append({
            "id": job_id,
            "title": m.group("title"),
            "company": m.group("company"),
            "location": m.group("location"),
            "market": m.group("market"),
            "url": _decode_url(m.group("url")),
            "short_code": m.group("code"),
            "submitted_on": m.group("submitted"),
            "is_active": m.group("active") == "true",
            "specialization": (m.group("spec") or "").lower(),
        })
    return out


def _is_design(title, spec):
    if design_title(title or ""):
        return True
    return (spec or "").lower() in _DESIGN_SPEC


def job_to_row(raw):
    if not isinstance(raw, dict) or not raw.get("is_active"):
        return None
    title = (raw.get("title") or "").strip()
    spec = raw.get("specialization") or ""
    if not _is_design(title, spec):
        return None
    company = (raw.get("company") or "").strip()
    location = (raw.get("location") or "").strip()
    market = (raw.get("market") or "").strip()
    if market and market.lower() not in (location or "").lower():
        if location:
            location = "%s · %s" % (location, market.title())
        else:
            location = market.title()
    url = (raw.get("url") or "").strip()
    code = (raw.get("short_code") or "").strip()
    if not url.startswith("http"):
        if code:
            url = "https://cherrydock.com/j/%s" % code
        else:
            return None
    posted_at = _parse_date(raw.get("submitted_on"))
    cd_id = "cherrydock:%s" % (raw.get("id") or code or "")

    item = parse_job_url(url, title_hint=title, posted_at=posted_at)
    if item:
        item["title"] = title[:180]
        if company:
            item["company"] = company[:120]
        if location:
            item["location"] = location[:160]
        # Keep ATS id for dedupe against companies.txt, but also stable when
        # the same role appears only via Cherrydock.
        return item

    return {
        "id": cd_id,
        "title": title[:180],
        "company": company[:120],
        "location": location[:160],
        "url": url,
        "source": "cherrydock",
        "posted_at": float(posted_at),
    }


def fetch_cherrydock():
    """Fetch Europe design roles from cherrydock.com/jobs."""
    try:
        r = HTTP.get(
            JOBS_URL,
            timeout=60,
            headers={"User-Agent": UA, "Accept": "text/html"},
        )
        r.raise_for_status()
        html = r.text
    except Exception as e:
        print("cherrydock page failed (%s)" % e, file=sys.stderr)
        return []

    raw = parse_jobs_html(html)
    rows, seen = [], set()
    for job in raw:
        item = job_to_row(job)
        if not item or item["id"] in seen:
            continue
        seen.add(item["id"])
        rows.append(item)
    print(
        "jobs cherrydock: %s design of %s listed" % (len(rows), len(raw)),
        file=sys.stderr,
    )
    return rows
