"""Public ATS job-board JSON feeds (Greenhouse, Ashby, Lever)."""

from __future__ import annotations

import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from kerning_fetch import HTTP, UA
from kerning_lib.jobs import design_title

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPANIES_PATH = os.path.join(_ROOT, "companies.txt")

_ATS_URL = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/%s/jobs",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/%s",
    "lever": "https://api.lever.co/v0/postings/%s?mode=json",
}

# Keep openings that look Europe-reachable (incl. remote / EMEA).
_EUROPE_LOC = (
    "europe", "emea",
    "germany", "netherlands", "france", "united kingdom", "england", "scotland",
    "wales", "ireland", "sweden", "denmark", "norway", "finland", "switzerland",
    "spain", "portugal", "belgium", "austria", "italy", "czech", "poland",
    "romania", "croatia", "hungary", "slovakia", "slovenia", "greece",
    "bulgaria", "estonia", "latvia", "lithuania", "luxembourg",
    "london", "berlin", "amsterdam", "paris", "stockholm", "copenhagen",
    "oslo", "helsinki", "zurich", "munich", "dublin", "lisbon", "madrid",
    "barcelona", "warsaw", "prague", "vienna", "brussels", "tallinn",
)
_US_MARKERS = (
    "united states", "usa", "u.s.", "us only", "us /", "us-", "canada",
    "san francisco", "new york", "bay area", "seattle", "austin",
    "los angeles", "chicago", "boston", "denver", "toronto", "vancouver",
)
_US_WORD = re.compile(r"(^|[^a-z])us([^a-z]|$)", re.I)


def _looks_us(text):
    if any(tok in text for tok in _US_MARKERS):
        return True
    return bool(_US_WORD.search(text))


def europe_location(location):
    """True when the posting looks open to Europe (or location unknown)."""
    text = (location or "").strip().lower()
    if not text:
        return True
    if any(tok in text for tok in _EUROPE_LOC):
        return True
    if any(tok in text for tok in ("remote", "worldwide", "global", "anywhere")):
        if _looks_us(text):
            return False
        return True
    return False


def load_companies(path=None):
    """Parse companies.txt lines like greenhouse:figma. Returns [(kind, slug)]."""
    path = path or COMPANIES_PATH
    out, seen = [], set()
    try:
        fh = open(path, encoding="utf-8")
    except OSError:
        return out
    with fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            line = line.split()[0]
            if ":" not in line:
                continue
            kind, _, slug = line.partition(":")
            kind, slug = kind.strip().lower(), slug.strip()
            if kind not in _ATS_URL or not slug:
                continue
            key = "%s:%s" % (kind, slug.lower())
            if key in seen:
                continue
            seen.add(key)
            out.append((kind, slug))
    return out


def _job_ts(raw):
    if raw is None or raw == "":
        return time.time()
    if isinstance(raw, (int, float)):
        v = float(raw)
        return v / 1000.0 if v > 1e12 else v
    text = str(raw).strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d",
    ):
        try:
            from datetime import datetime, timezone

            dt = datetime.strptime(text.replace("+00:00", "Z"), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return time.time()


def _greenhouse_jobs(slug, payload):
    rows = []
    company = slug.replace("-", " ").title()
    for j in payload.get("jobs") or []:
        title = (j.get("title") or "").strip()
        if not design_title(title):
            continue
        job_id = j.get("id")
        if job_id is None:
            continue
        loc = ""
        loc_obj = j.get("location") or {}
        if isinstance(loc_obj, dict):
            loc = (loc_obj.get("name") or "").strip()
        if not europe_location(loc):
            continue
        url = (j.get("absolute_url") or "").strip()
        if not url:
            url = "https://boards.greenhouse.io/%s/jobs/%s" % (slug, job_id)
        rows.append({
            "id": "greenhouse:%s:%s" % (slug.lower(), job_id),
            "title": title,
            "company": company,
            "location": loc,
            "url": url,
            "source": "greenhouse",
            "posted_at": _job_ts(j.get("updated_at") or j.get("created_at")),
        })
    return rows


def _ashby_jobs(slug, payload):
    rows = []
    company = slug.replace("-", " ").title()
    for j in payload.get("jobs") or []:
        title = (j.get("title") or "").strip()
        if not design_title(title):
            continue
        job_id = j.get("id") or j.get("jobId")
        if not job_id:
            continue
        loc = (j.get("location") or "").strip()
        if not loc:
            locs = j.get("address") or {}
            if isinstance(locs, dict):
                loc = (locs.get("postalAddress") or "").strip()
        if not europe_location(loc):
            continue
        url = (j.get("jobUrl") or j.get("applyUrl") or "").strip()
        if not url:
            url = "https://jobs.ashbyhq.com/%s/%s" % (slug, job_id)
        rows.append({
            "id": "ashby:%s:%s" % (slug.lower(), job_id),
            "title": title,
            "company": (j.get("department") and company) or company,
            "location": loc,
            "url": url,
            "source": "ashby",
            "posted_at": _job_ts(
                j.get("publishedAt") or j.get("updatedAt") or j.get("createdAt")
            ),
        })
    return rows


def _lever_jobs(slug, payload):
    rows = []
    company = slug.replace("-", " ").title()
    listings = payload if isinstance(payload, list) else (payload.get("data") or [])
    for j in listings:
        title = (j.get("text") or j.get("title") or "").strip()
        if not design_title(title):
            continue
        job_id = j.get("id") or j.get("uid")
        if not job_id:
            continue
        cats = j.get("categories") or {}
        loc = ""
        if isinstance(cats, dict):
            loc = (cats.get("location") or "").strip()
        if not europe_location(loc):
            continue
        url = (j.get("hostedUrl") or j.get("applyUrl") or "").strip()
        if not url:
            url = "https://jobs.lever.co/%s/%s" % (slug, job_id)
        rows.append({
            "id": "lever:%s:%s" % (slug.lower(), job_id),
            "title": title,
            "company": company,
            "location": loc,
            "url": url,
            "source": "lever",
            "posted_at": _job_ts(j.get("createdAt")),
        })
    return rows


_PARSERS = {
    "greenhouse": _greenhouse_jobs,
    "ashby": _ashby_jobs,
    "lever": _lever_jobs,
}


def fetch_board(kind, slug):
    url = _ATS_URL[kind] % slug
    try:
        r = HTTP.get(url, timeout=45, headers={"User-Agent": UA, "Accept": "application/json"})
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        print("ats %s:%s failed (%s)" % (kind, slug, e), file=sys.stderr)
        return []
    return _PARSERS[kind](slug, data)


def fetch_ats_jobs(companies=None):
    """Fetch design roles from every board in companies.txt."""
    companies = companies if companies is not None else load_companies()
    if not companies:
        print("ats: no companies listed, skipping", file=sys.stderr)
        return []

    def one(pair):
        return fetch_board(pair[0], pair[1])

    rows = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for got in ex.map(one, companies):
            rows.extend(got)
    return rows
