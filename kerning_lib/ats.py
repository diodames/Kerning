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
    "workable": "https://apply.workable.com/api/v1/widget/accounts/%s",
    "personio": "https://%s.jobs.personio.de/xml",
    "teamtailor": "https://%s.teamtailor.com/jobs.rss",
    "recruitee": "https://%s.recruitee.com/api/offers/",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/%s/postings",
}
_LEVER_EU = "https://api.eu.lever.co/v0/postings/%s?mode=json"

# Keep openings that look Europe-reachable (incl. remote / EMEA).
_EUROPE_LOC = (
    "europe", "emea",
    "germany", "netherlands", "france", "united kingdom", "england", "scotland",
    "wales", "ireland", "sweden", "denmark", "norway", "finland", "switzerland",
    "spain", "portugal", "belgium", "austria", "italy", "czech", "poland",
    "romania", "croatia", "hungary", "slovakia", "slovenia", "greece",
    "bulgaria", "estonia", "latvia", "lithuania",     "luxembourg", "ukraine", "kyiv",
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
        "%Y-%m-%d %H:%M:%S UTC",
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


def _workable_jobs(slug, payload):
    rows = []
    company = (payload.get("name") or slug.replace("-", " ").title()).strip()
    for j in payload.get("jobs") or []:
        title = (j.get("title") or "").strip()
        if not design_title(title):
            continue
        code = (j.get("shortcode") or "").strip()
        if not code:
            continue
        places = []
        for loc in j.get("locations") or []:
            if isinstance(loc, dict):
                places.append(", ".join(
                    p for p in (loc.get("city"), loc.get("country")) if p
                ))
        if not places:
            places.append(", ".join(p for p in (j.get("city"), j.get("country")) if p))
        location = "; ".join(p for p in places if p)
        if not europe_location(location):
            continue
        url = (j.get("url") or j.get("shortlink") or "").strip()
        if not url:
            url = "https://apply.workable.com/j/%s" % code
        rows.append({
            "id": "workable:%s" % code.upper(),
            "title": title,
            "company": company,
            "location": location,
            "url": url,
            "source": "workable",
            "posted_at": _job_ts(j.get("published_on") or j.get("created_at")),
        })
    return rows


def _personio_jobs(slug, xml_text):
    import xml.etree.ElementTree as ET

    rows = []
    try:
        root = ET.fromstring(xml_text or "")
    except ET.ParseError:
        return rows
    for pos in root.findall("position"):
        title = (pos.findtext("name") or "").strip()
        if not design_title(title):
            continue
        job_id = (pos.findtext("id") or "").strip()
        if not job_id:
            continue
        offices = [pos.findtext("office") or ""]
        extra = pos.find("additionalOffices")
        if extra is not None:
            offices.extend(o.text or "" for o in extra.findall("office"))
        location = ", ".join(o.strip() for o in offices if o and o.strip())
        if not europe_location(location):
            continue
        company = (pos.findtext("subcompany") or "").strip()
        company = re.sub(r"\s+", " ", company) or slug.replace("-", " ").title()
        url = (pos.findtext("applyUrl") or "").strip()
        if not url:
            url = "https://%s.jobs.personio.de/job/%s" % (slug, job_id)
        rows.append({
            "id": "personio:%s:%s" % (slug.lower(), job_id),
            "title": title,
            "company": company,
            "location": location,
            "url": url,
            "source": "personio",
            "posted_at": _job_ts(pos.findtext("createdAt")),
        })
    return rows


def _teamtailor_jobs(slug, xml_text):
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    rows = []
    try:
        root = ET.fromstring(xml_text or "")
    except ET.ParseError:
        return rows
    ns = {"tt": "https://teamtailor.com/locations"}
    company = (root.findtext(".//channel/title") or slug.replace("-", " ").title()).strip()
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        if not design_title(title):
            continue
        link = (item.findtext("link") or "").strip()
        match = re.search(r"/jobs/(\d+)", link)
        if not match:
            continue
        job_id = match.group(1)
        cities, countries = [], []
        for loc in item.findall(".//tt:location", ns):
            city = (loc.findtext("tt:city", default="", namespaces=ns) or "").strip()
            country = (loc.findtext("tt:country", default="", namespaces=ns) or "").strip()
            if city:
                cities.append(city)
            if country:
                countries.append(country)
        location = ", ".join(cities + countries)
        if not europe_location(location):
            continue
        posted = time.time()
        raw_date = item.findtext("pubDate") or ""
        try:
            posted = parsedate_to_datetime(raw_date).timestamp()
        except (TypeError, ValueError, IndexError, OverflowError):
            pass
        rows.append({
            "id": "teamtailor:%s:%s" % (slug.lower(), job_id),
            "title": title,
            "company": company,
            "location": location,
            "url": link.split("?")[0],
            "source": "teamtailor",
            "posted_at": posted,
        })
    return rows


def _recruitee_jobs(slug, payload):
    rows = []
    company = slug.replace("-", " ").title()
    for j in payload.get("offers") or []:
        title = (j.get("title") or "").strip()
        if not design_title(title):
            continue
        offer_slug = (j.get("slug") or "").strip()
        if not offer_slug:
            continue
        location = (j.get("location") or "").strip()
        if not location:
            location = ", ".join(p for p in (j.get("city"), j.get("country")) if p)
        if not europe_location(location):
            continue
        url = (j.get("careers_url") or "").strip()
        if not url:
            url = "https://%s.recruitee.com/o/%s" % (slug, offer_slug)
        rows.append({
            "id": "recruitee:%s:%s" % (slug.lower(), offer_slug.lower()),
            "title": title,
            "company": company,
            "location": location,
            "url": url,
            "source": "recruitee",
            "posted_at": _job_ts(j.get("published_at")),
        })
    return rows


def _smartrecruiters_jobs(slug, payload):
    rows = []
    for j in payload.get("content") or []:
        title = (j.get("name") or "").strip()
        if not design_title(title):
            continue
        job_id = str(j.get("id") or "").strip()
        if not job_id:
            continue
        company_obj = j.get("company") if isinstance(j.get("company"), dict) else {}
        company = (company_obj.get("name") or slug).strip()
        loc = j.get("location") if isinstance(j.get("location"), dict) else {}
        location = (loc.get("fullLocation") or "").strip()
        if not location:
            location = ", ".join(
                p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p
            )
        if not europe_location(location):
            continue
        url = "https://jobs.smartrecruiters.com/%s/%s" % (slug, job_id)
        rows.append({
            "id": "smartrecruiters:%s:%s" % (slug.lower(), job_id),
            "title": title,
            "company": company,
            "location": location,
            "url": url,
            "source": "smartrecruiters",
            "posted_at": _job_ts(j.get("releasedDate")),
        })
    return rows


_PARSERS = {
    "greenhouse": _greenhouse_jobs,
    "ashby": _ashby_jobs,
    "lever": _lever_jobs,
    "workable": _workable_jobs,
    "personio": _personio_jobs,
    "teamtailor": _teamtailor_jobs,
    "recruitee": _recruitee_jobs,
    "smartrecruiters": _smartrecruiters_jobs,
}
_TEXT_PARSERS = {"personio", "teamtailor"}


def _fetch_url(url):
    r = HTTP.get(url, timeout=45, headers={"User-Agent": UA, "Accept": "*/*"})
    r.raise_for_status()
    return r


def fetch_board(kind, slug):
    if kind == "smartrecruiters":
        return _fetch_smartrecruiters(slug)
    url = _ATS_URL[kind] % slug
    try:
        r = _fetch_url(url)
    except Exception as e:
        print("ats %s:%s failed (%s)" % (kind, slug, e), file=sys.stderr)
        return []
    if kind in _TEXT_PARSERS:
        return _PARSERS[kind](slug, r.text)
    try:
        data = r.json()
    except Exception as e:
        print("ats %s:%s failed (%s)" % (kind, slug, e), file=sys.stderr)
        return []
    # US Lever host often returns [] for EU-hosted companies.
    if kind == "lever" and isinstance(data, list) and not data:
        try:
            data = _fetch_url(_LEVER_EU % slug).json()
        except Exception as e:
            print("ats lever:%s eu failed (%s)" % (slug, e), file=sys.stderr)
            return []
    return _PARSERS[kind](slug, data)


def _fetch_smartrecruiters(slug):
    """q= is loose, so pull designer and ux and keep design titles."""
    rows, seen = [], set()
    base = _ATS_URL["smartrecruiters"] % slug
    for q in ("designer", "ux"):
        try:
            r = _fetch_url("%s?limit=100&q=%s" % (base, q))
            data = r.json()
        except Exception as e:
            print("ats smartrecruiters:%s %s failed (%s)" % (slug, q, e), file=sys.stderr)
            continue
        for item in _smartrecruiters_jobs(slug, data):
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            rows.append(item)
    return rows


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
