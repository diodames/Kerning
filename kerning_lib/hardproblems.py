"""Hard Problems (hardproblems.com/jobs) — remote Europe design roles.

Listings are embedded in the Next.js flight payload on /jobs (no public API).
We keep design roles that are Remote and Europe-eligible (not US-only remote).
"""

from __future__ import annotations

import hashlib
import re
import sys
import time
from datetime import datetime, timezone

from kerning_fetch import HTTP, UA, canonical
from kerning_lib.jobs import design_title
from kerning_lib.social_jobs import parse_job_url

JOBS_URL = "https://www.hardproblems.com/jobs"

# Escaped JSON objects in the RSC payload (field order is stable today).
_JOB_REC = re.compile(
    r'\{\\"url\\":\\"(?P<url>[^\\]+)\\",'
    r'\\"city\\":\\"(?P<city>[^\\]*)\\",'
    r'\\"date\\":\\"(?P<date>[^\\]*)\\",'
    r'\\"role\\":\\"(?P<role>[^\\]*)\\",'
    r'\\"title\\":\\"(?P<title>[^\\]+)\\",'
    r'\\"remote\\":\\"(?P<remote>[^\\]*)\\",'
    r'\\"salary\\":\\"(?P<salary>[^\\]*)\\",'
    r'\\"sector\\":\\"(?P<sector>[^\\]*)\\",'
    r'\\"company\\":\\"(?P<company>[^\\]+)\\",'
    r'\\"country\\":\\"(?P<country>[^\\]*)\\"',
)

_DESIGN_ROLE = re.compile(
    r"\b(product design|ux design|ui design|graphic design|service design|"
    r"user research|motion design|industrial design)\b",
    re.I,
)

_EU_COUNTRIES = {
    "uk", "united kingdom", "england", "scotland", "wales",
    "germany", "netherlands", "france", "spain", "portugal", "italy",
    "belgium", "austria", "switzerland", "sweden", "denmark", "norway",
    "finland", "ireland", "poland", "czech", "czechia", "czech republic",
    "slovakia", "hungary", "romania", "croatia", "slovenia", "greece",
    "bulgaria", "estonia", "latvia", "lithuania", "luxembourg",
}

_REMOTE_OK = re.compile(r"\bremote\b", re.I)
_REMOTE_BLOCK = re.compile(
    r"remote\s*\((?:us|usa|u\.s\.|canada|australia|india)[^)]*\)|"
    r"us-based|usa-based|canada-based|australia-based",
    re.I,
)
_EU_REMOTE = re.compile(
    r"remote\s*\((?:uk|eu|europe|emea|germany|netherlands|france)[^)]*\)|"
    r"(?:uk|eu|europe|emea)-based",
    re.I,
)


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


def _is_design(title, role):
    if design_title(title or ""):
        return True
    return bool(_DESIGN_ROLE.search(role or ""))


def _europe_country(country):
    c = (country or "").strip().lower()
    if not c:
        return False
    if c in _EU_COUNTRIES:
        return True
    return any(c == x or c.startswith(x + " ") for x in _EU_COUNTRIES)


def remote_europe(remote, country, city=""):
    """True for Remote roles open to Europe (not US/CA/AU-only remote)."""
    remote = (remote or "").strip()
    if not _REMOTE_OK.search(remote):
        return False
    if _REMOTE_BLOCK.search(remote):
        return False
    if _EU_REMOTE.search(remote):
        return True
    if _europe_country(country):
        return True
    # Plain "Remote" with no country — only keep if city/country hint Europe.
    blob = "%s %s %s" % (remote, country or "", city or "")
    if re.search(
        r"\b(europe|emea|london|berlin|amsterdam|paris|lisbon|dublin)\b",
        blob,
        re.I,
    ):
        return True
    return False


def parse_jobs_html(html):
    """Return raw job dicts from the /jobs page HTML."""
    out = []
    seen = set()
    for m in _JOB_REC.finditer(html or ""):
        url = m.group("url").replace("\\/", "/")
        if url in seen:
            continue
        seen.add(url)
        out.append({
            "url": url,
            "city": m.group("city"),
            "date": m.group("date"),
            "role": m.group("role"),
            "title": m.group("title"),
            "remote": m.group("remote"),
            "company": m.group("company"),
            "country": m.group("country"),
        })
    return out


def job_to_row(raw):
    if not isinstance(raw, dict):
        return None
    title = (raw.get("title") or "").strip()
    role = (raw.get("role") or "").strip()
    if not _is_design(title, role):
        return None
    remote = raw.get("remote") or ""
    country = raw.get("country") or ""
    city = raw.get("city") or ""
    if not remote_europe(remote, country, city):
        return None
    url = (raw.get("url") or "").strip()
    if not url.startswith("http"):
        return None
    company = (raw.get("company") or "").strip()
    loc_parts = [p for p in (remote, city, country) if p]
    location = " · ".join(loc_parts)
    posted_at = _parse_date(raw.get("date"))

    item = parse_job_url(url, title_hint=title, posted_at=posted_at)
    if item:
        if company and not item.get("company"):
            item["company"] = company[:120]
        if location and not item.get("location"):
            item["location"] = location[:160]
        item["title"] = title[:180]
        return item

    digest = hashlib.sha1(canonical(url).encode("utf-8")).hexdigest()[:12]
    return {
        "id": "hardproblems:%s" % digest,
        "title": title[:180],
        "company": company[:120],
        "location": location[:160],
        "url": url,
        "source": "hardproblems",
        "posted_at": float(posted_at),
    }


def fetch_hardproblems():
    """Fetch remote Europe design roles from hardproblems.com/jobs."""
    try:
        r = HTTP.get(
            JOBS_URL,
            timeout=60,
            headers={"User-Agent": UA, "Accept": "text/html"},
        )
        r.raise_for_status()
        html = r.text
    except Exception as e:
        print("hardproblems page failed (%s)" % e, file=sys.stderr)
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
        "jobs hardproblems: %s remote-EU design of %s listed"
        % (len(rows), len(raw)),
        file=sys.stderr,
    )
    return rows
