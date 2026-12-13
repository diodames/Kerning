"""StartupJobs.cz design roles via the public offers sitemap + JobPosting JSON-LD.

www.startupjobs.cz allows crawling (robots Allow: /). The company API at
back.startupjobs.cz / api.startupjobs.cz is Bearer-only or Disallow — skip it.
"""

from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlparse

from kerning_fetch import HTTP, UA
from kerning_lib.jobs import design_title

SITEMAP_URL = "https://www.startupjobs.cz/sitemap/offers.xml"
_OFFER_LOC = re.compile(
    r"<loc>\s*(https://www\.startupjobs\.cz/nabidka/\d+/[^<\s]+)\s*</loc>",
    re.I,
)
# Slug tokens that look like design roles (word-ish boundaries so "luxusnich" ≠ ux).
_SLUG_DESIGN = re.compile(
    r"(^|-)("
    r"ux|ui-?ux|ux-?ui|product-?design(?:er)?|graphic-?design(?:er)?|"
    r"brand-?design(?:er)?|web-?design(?:er)?|webdesigner|design-system|"
    r"visual-design(?:er)?|interaction-design(?:er)?|creative-director|"
    r"grafick(?:y|ý)?-?design(?:er)?|design(?:er|ér)|"
    r"produktov[yý]-?design(?:er)?"
    r")(-|$)",
    re.I,
)
_SLUG_EXCLUDE = re.compile(
    r"(manazer|manager|developer|engineer|sales|product-manager|"
    r"product-owner|business-analyst|solution-designer|cartographer|"
    r"obchodnik|game-artist|game-designer)",
    re.I,
)


def _slug_looks_design(url):
    path = urlparse(url).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1]
    if not slug or _SLUG_EXCLUDE.search(slug):
        return False
    return bool(_SLUG_DESIGN.search(slug))


def list_offer_urls(sitemap_xml):
    """Return offer URLs from the sitemap whose slug looks design-related."""
    urls = []
    seen = set()
    for m in _OFFER_LOC.finditer(sitemap_xml or ""):
        url = m.group(1).strip()
        if url in seen:
            continue
        seen.add(url)
        if _slug_looks_design(url):
            urls.append(url)
    return urls


def _parse_posted(text):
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
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return time.time()


def _location_from_jobposting(obj):
    loc = obj.get("jobLocation")
    if isinstance(loc, list) and loc:
        loc = loc[0]
    if not isinstance(loc, dict):
        return ""
    addr = loc.get("address") or {}
    if isinstance(addr, dict):
        parts = [
            addr.get("addressLocality") or "",
            addr.get("addressRegion") or "",
            addr.get("addressCountry") or "",
        ]
        return ", ".join(p for p in parts if p).strip(", ")
    return ""


def extract_jobposting(html):
    """Pull the JobPosting object out of schema.org JSON-LD in the page."""
    if not html or "JobPosting" not in html:
        return None
    idx = html.find('"@type":"JobPosting"')
    if idx < 0:
        idx = html.find('"@type": "JobPosting"')
    if idx < 0:
        return None
    start = html.rfind("{", 0, idx)
    if start < 0:
        return None
    depth = 0
    for i, ch in enumerate(html[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html[start : i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def jobposting_to_row(obj, fallback_url=""):
    if not isinstance(obj, dict):
        return None
    title = (obj.get("title") or "").strip()
    if not design_title(title):
        return None
    ident = obj.get("identifier") or {}
    offer_id = ""
    if isinstance(ident, dict):
        offer_id = str(ident.get("value") or "").strip()
    url = (obj.get("url") or fallback_url or "").strip()
    if not offer_id and url:
        m = re.search(r"/nabidka/(\d+)/", url)
        if m:
            offer_id = m.group(1)
    if not offer_id or not url:
        return None
    org = obj.get("hiringOrganization") or {}
    company = ""
    if isinstance(org, dict):
        company = (org.get("name") or "").strip()
    return {
        "id": "startupjobs:%s" % offer_id,
        "title": title,
        "company": company or "StartupJobs",
        "location": _location_from_jobposting(obj) or "Czechia",
        "url": url,
        "source": "startupjobs",
        "posted_at": _parse_posted(obj.get("datePosted")),
    }


def _fetch_one(url):
    try:
        r = HTTP.get(
            url,
            timeout=30,
            headers={"User-Agent": UA, "Accept": "text/html"},
        )
        r.raise_for_status()
        return jobposting_to_row(extract_jobposting(r.text), fallback_url=url)
    except Exception as e:
        print("startupjobs %s failed (%s)" % (url, e), file=sys.stderr)
        return None


def fetch_startupjobs(max_offers=40):
    """Fetch design roles from StartupJobs.cz (sitemap → detail JobPosting)."""
    try:
        r = HTTP.get(
            SITEMAP_URL,
            timeout=45,
            headers={"User-Agent": UA, "Accept": "application/xml"},
        )
        r.raise_for_status()
        xml = r.text
    except Exception as e:
        print("startupjobs sitemap failed (%s)" % e, file=sys.stderr)
        return []

    urls = list_offer_urls(xml)[: max(0, int(max_offers))]
    if not urls:
        print("startupjobs: no design-looking offers in sitemap", file=sys.stderr)
        return []

    rows = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for row in ex.map(_fetch_one, urls):
            if row:
                rows.append(row)
    print("jobs startupjobs: %s" % len(rows), file=sys.stderr)
    return rows
