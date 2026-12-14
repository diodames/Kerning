"""Structured Europe / remote-design job boards from the Kerning sources sheet.

P1 feeds with public RSS or JSON (tested 14 Dec 2026). Prefer employer or
board job URLs; filter to design titles and Europe-reachable locations.
"""

from __future__ import annotations

import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from kerning_fetch import HTTP, UA
from kerning_lib.ats import europe_location
from kerning_lib.jobs import design_title
from kerning_lib.social_jobs import parse_job_url

_EU_COUNTRY = frozenset({
    "albania", "andorra", "austria", "belarus", "belgium", "bosnia",
    "bosnia and herzegovina", "bulgaria", "croatia", "cyprus", "czech",
    "czech republic", "czechia", "denmark", "estonia", "finland", "france",
    "germany", "greece", "hungary", "iceland", "ireland", "italy", "kosovo",
    "latvia", "liechtenstein", "lithuania", "luxembourg", "malta", "moldova",
    "monaco", "montenegro", "netherlands", "north macedonia", "norway",
    "poland", "portugal", "romania", "san marino", "serbia", "slovakia",
    "slovenia", "spain", "sweden", "switzerland", "ukraine", "united kingdom",
    "uk", "england", "scotland", "wales", "vatican",
})

_EU_REGION = re.compile(
    r"\b(europe|european|emea|eu\b|remote\s*europe|uk\s*only|uk\s*/\s*eu)\b",
    re.I,
)
_US_COUNTRY = re.compile(
    r"united states|usa\b|u\.s\.a?\.?|canada|india|australia|brazil|"
    r"mexico|singapore|nigeria|ghana|kenya|philippines",
    re.I,
)

_HIMALAYA_COUNTRIES = ("DE", "GB", "NL", "FR", "PL", "SE", "CZ", "ES", "IE", "PT")
_HIMALAYA_QUERIES = ("product designer", "ux designer", "ui designer", "brand designer")
_JOBTECH_QUERIES = (
    "ux designer",
    "product designer",
    "UI designer",
    "produktdesigner",
    "tjänstedesigner",
)


def _strip_utm(url):
    if not url:
        return ""
    try:
        parts = urlparse(str(url).strip())
    except ValueError:
        return str(url).strip()
    if not parts.query:
        return urlunparse(parts._replace(fragment=""))
    qs = parse_qs(parts.query, keep_blank_values=True)
    keep = {k: v for k, v in qs.items() if not k.lower().startswith("utm_")}
    query = urlencode(keep, doseq=True)
    return urlunparse(parts._replace(query=query, fragment=""))


def _parse_ts(raw):
    if raw is None or raw == "":
        return time.time()
    if isinstance(raw, (int, float)):
        v = float(raw)
        return v / 1000.0 if v > 1e12 else v
    text = str(raw).strip()
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    text = text.replace("+00:00", "Z")
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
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


def _xml_text(el, *names):
    if el is None:
        return ""
    for name in names:
        child = el.find(name)
        if child is not None and (child.text or "").strip():
            return child.text.strip()
        # bare local name
        for c in el:
            tag = c.tag.rsplit("}", 1)[-1]
            if tag == name and (c.text or "").strip():
                return c.text.strip()
    return ""


def _row(job_id, title, company, location, url, source, posted_at):
    url = _strip_utm(url)
    if not url.startswith("http") or not title or not job_id:
        return None
    item = parse_job_url(url, title_hint=title, posted_at=posted_at)
    if item:
        item["title"] = title[:180]
        if company:
            item["company"] = company[:120]
        if location:
            item["location"] = location[:160]
        return item
    return {
        "id": job_id,
        "title": title[:180],
        "company": (company or "")[:120],
        "location": (location or "")[:160],
        "url": url,
        "source": source,
        "posted_at": float(posted_at or time.time()),
    }


def _wwr_europe(region, country):
    region = (region or "").strip()
    country = (country or "").strip()
    blob = "%s %s" % (region, country)
    if _EU_REGION.search(blob):
        return True
    # Country field often includes a flag emoji + name.
    low = re.sub(r"[^\w\s]", " ", country.lower())
    low = re.sub(r"\s+", " ", low).strip()
    for eu in _EU_COUNTRY:
        if eu in low:
            return True
    if re.search(r"\b(anywhere|worldwide|global|world)\b", region, re.I):
        # Worldwide remote: drop clear US/CA/IN home bases.
        if country and _US_COUNTRY.search(country) and not any(
            eu in low for eu in _EU_COUNTRY
        ):
            return False
        return True
    if not country and not region:
        return True
    return europe_location(blob)


def parse_wwr_rss(xml_text):
    """Parse We Work Remotely design RSS into job rows (Europe-filtered)."""
    out = []
    try:
        root = ET.fromstring(xml_text or "")
    except ET.ParseError:
        return out
    for item in root.findall(".//item"):
        title_raw = _xml_text(item, "title")
        link = _strip_utm(_xml_text(item, "link") or _xml_text(item, "guid"))
        region = _xml_text(item, "region")
        country = _xml_text(item, "country")
        company, title = "", title_raw
        if ":" in title_raw:
            company, _, title = title_raw.partition(":")
            company, title = company.strip(), title.strip()
        if not design_title(title) and not design_title(title_raw):
            continue
        if not _wwr_europe(region, country):
            continue
        loc = " · ".join(p for p in (region, country) if p)
        guid = _xml_text(item, "guid") or link
        slug = urlparse(guid).path.rstrip("/").split("/")[-1] or guid
        posted = _parse_ts(_xml_text(item, "pubDate"))
        row = _row(
            "wwr:%s" % slug,
            title or title_raw,
            company,
            loc,
            link,
            "wwr",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_wwr():
    url = "https://weworkremotely.com/categories/remote-design-jobs.rss"
    try:
        r = HTTP.get(url, timeout=45, headers={"User-Agent": UA, "Accept": "application/rss+xml"})
        r.raise_for_status()
        rows = parse_wwr_rss(r.text)
    except Exception as e:
        print("wwr: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs wwr: %s Europe design" % len(rows), file=sys.stderr)
    return rows


def _himalayas_europe(restrictions):
    if not restrictions:
        return True
    if not isinstance(restrictions, list):
        return europe_location(str(restrictions))
    names = [str(x).strip().lower() for x in restrictions if x]
    if not names:
        return True
    if any(n in _EU_COUNTRY or n.replace("the ", "") in _EU_COUNTRY for n in names):
        return True
    # Worldwide lists that include EU + US still count as Europe-reachable.
    if any(n in _EU_COUNTRY for n in names):
        return True
    return False


def parse_himalayas_jobs(payload):
    out = []
    jobs = (payload or {}).get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return out
    for job in jobs:
        if not isinstance(job, dict):
            continue
        title = (job.get("title") or "").strip()
        if not design_title(title) and not re.search(
            r"\b(design(?:er|s)?|ux|ui)\b", title, re.I
        ):
            continue
        if not _himalayas_europe(job.get("locationRestrictions")):
            continue
        company = (job.get("companyName") or "").strip()
        url = _strip_utm(job.get("applicationLink") or job.get("guid") or "")
        loc_parts = job.get("locationRestrictions") or []
        location = ", ".join(str(x) for x in loc_parts[:6]) if loc_parts else "Remote"
        guid = (job.get("guid") or url or title).rstrip("/")
        slug = guid.split("/")[-1] or guid
        posted = _parse_ts(job.get("pubDate"))
        row = _row(
            "himalayas:%s" % slug,
            title,
            company,
            location,
            url,
            "himalayas",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_himalayas():
    rows, seen = [], set()
    for country in _HIMALAYA_COUNTRIES:
        for q in _HIMALAYA_QUERIES:
            url = (
                "https://himalayas.app/jobs/api/search?q=%s&country=%s&sort=recent"
                % (q.replace(" ", "%20"), country)
            )
            try:
                r = HTTP.get(
                    url,
                    timeout=30,
                    headers={"User-Agent": UA, "Accept": "application/json"},
                )
                r.raise_for_status()
                payload = r.json() if hasattr(r, "json") else json.loads(r.text)
            except Exception as e:
                print("himalayas %s/%s: failed (%s)" % (country, q, e), file=sys.stderr)
                continue
            for item in parse_himalayas_jobs(payload):
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                rows.append(item)
    print("jobs himalayas: %s" % len(rows), file=sys.stderr)
    return rows


def parse_jobicy_jobs(payload):
    out = []
    jobs = (payload or {}).get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return out
    for job in jobs:
        if not isinstance(job, dict):
            continue
        title = (job.get("jobTitle") or job.get("title") or "").strip()
        if not design_title(title) and not re.search(r"\bdesign", title, re.I):
            continue
        geo = (job.get("jobGeo") or "").strip()
        if geo and not europe_location(geo) and not _EU_REGION.search(geo):
            # geo=europe query should already be EU; still drop obvious non-EU.
            if _US_COUNTRY.search(geo) and not any(
                eu in geo.lower() for eu in _EU_COUNTRY
            ):
                continue
        company = (job.get("companyName") or "").strip()
        url = _strip_utm(job.get("url") or "")
        job_id = str(job.get("id") or job.get("jobSlug") or url)
        posted = _parse_ts(job.get("pubDate"))
        row = _row(
            "jobicy:%s" % job_id,
            title,
            company,
            geo or "Remote · Europe",
            url,
            "jobicy",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_jobicy():
    url = "https://jobicy.com/api/jobs?geo=europe&industry=design-multimedia&count=50"
    try:
        r = HTTP.get(
            url,
            timeout=40,
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        r.raise_for_status()
        payload = r.json() if hasattr(r, "json") else json.loads(r.text)
        rows = parse_jobicy_jobs(payload)
    except Exception as e:
        print("jobicy: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs jobicy: %s" % len(rows), file=sys.stderr)
    return rows


def parse_arbeitnow_jobs(payload):
    out = []
    jobs = (payload or {}).get("data") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return out
    for job in jobs:
        if not isinstance(job, dict):
            continue
        title = (job.get("title") or "").strip()
        if not design_title(title):
            continue
        location = (job.get("location") or "").strip()
        if job.get("remote") and "remote" not in location.lower():
            location = (location + " · Remote").strip(" ·")
        if not europe_location(location or ("Remote" if job.get("remote") else "")):
            continue
        company = (job.get("company_name") or "").strip()
        url = _strip_utm(job.get("url") or "")
        slug = (job.get("slug") or "").strip() or url
        posted = _parse_ts(job.get("created_at"))
        row = _row(
            "arbeitnow:%s" % slug,
            title,
            company,
            location,
            url,
            "arbeitnow",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_arbeitnow(pages=3):
    rows, seen = [], set()
    for page in range(1, max(1, int(pages)) + 1):
        url = "https://www.arbeitnow.com/api/job-board-api?page=%s" % page
        try:
            r = HTTP.get(
                url,
                timeout=45,
                headers={"User-Agent": UA, "Accept": "application/json"},
            )
            r.raise_for_status()
            payload = r.json() if hasattr(r, "json") else json.loads(r.text)
        except Exception as e:
            print("arbeitnow page %s: failed (%s)" % (page, e), file=sys.stderr)
            break
        batch = parse_arbeitnow_jobs(payload)
        for item in batch:
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            rows.append(item)
        data = (payload or {}).get("data") if isinstance(payload, dict) else None
        if not data:
            break
    print("jobs arbeitnow: %s" % len(rows), file=sys.stderr)
    return rows


def parse_justjoin_jobs(payload):
    out = []
    jobs = (payload or {}).get("data") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return out
    for job in jobs:
        if not isinstance(job, dict):
            continue
        title = (job.get("title") or "").strip()
        if not design_title(title) and not re.search(r"\b(ux|ui|design)", title, re.I):
            continue
        company = (job.get("companyName") or "").strip()
        city = (job.get("city") or "").strip()
        workplace = (job.get("workplaceType") or "").strip()
        location = " · ".join(p for p in (city, workplace.title() if workplace else "") if p)
        slug = (job.get("slug") or "").strip()
        url = "https://justjoin.it/job-offer/%s" % slug if slug else ""
        apply = (job.get("applyUrl") or "").strip()
        if apply.startswith("http"):
            # Prefer stable Just Join page for Kerning; applyUrl may be ATS.
            pass
        guid = (job.get("guid") or slug or title).strip()
        posted = _parse_ts(job.get("publishedAt") or job.get("lastPublishedAt"))
        row = _row(
            "justjoin:%s" % guid,
            title,
            company,
            location or "Poland",
            url,
            "justjoin",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_justjoin():
    url = (
        "https://justjoin.it/api/candidate-api/offers"
        "?categories=ux&sortBy=publishedAt&orderBy=descending&perPage=100"
    )
    try:
        r = HTTP.get(
            url,
            timeout=40,
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        r.raise_for_status()
        payload = r.json() if hasattr(r, "json") else json.loads(r.text)
        rows = parse_justjoin_jobs(payload)
    except Exception as e:
        print("justjoin: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs justjoin: %s" % len(rows), file=sys.stderr)
    return rows


def parse_dou_rss(xml_text):
    out = []
    try:
        root = ET.fromstring(xml_text or "")
    except ET.ParseError:
        return out
    for item in root.findall(".//item"):
        title = _xml_text(item, "title")
        link = _strip_utm(_xml_text(item, "link") or _xml_text(item, "guid"))
        if not title or not link:
            continue
        # Design category feed — keep unless clearly non-design.
        if not design_title(title) and not re.search(
            r"design|дизайнер|графічн|ux|ui|арт.?директор", title, re.I
        ):
            continue
        guid = _xml_text(item, "guid") or link
        m = re.search(r"/vacancies/(\d+)", guid)
        job_id = m.group(1) if m else guid.rstrip("/").split("/")[-1]
        company = ""
        cm = re.search(r"\bв\s+(.+?)(?:,\s*\$|,?\s*$)", title)
        if cm:
            company = cm.group(1).strip()
        posted = _parse_ts(_xml_text(item, "pubDate"))
        row = _row(
            "dou:%s" % job_id,
            title,
            company,
            "Ukraine",
            link,
            "dou",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_dou():
    url = "https://jobs.dou.ua/vacancies/feeds/?category=Design"
    try:
        r = HTTP.get(
            url,
            timeout=40,
            headers={"User-Agent": UA, "Accept": "application/rss+xml"},
        )
        r.raise_for_status()
        rows = parse_dou_rss(r.text)
    except Exception as e:
        print("dou: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs dou: %s" % len(rows), file=sys.stderr)
    return rows


def parse_jobtech_hits(payload):
    out = []
    hits = (payload or {}).get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        return out
    for job in hits:
        if not isinstance(job, dict) or job.get("removed"):
            continue
        title = (job.get("headline") or "").strip()
        if not design_title(title) and not re.search(
            r"\b(ux|ui|design|designer|produktdesign|tjänstedesign)\b", title, re.I
        ):
            continue
        emp = job.get("employer") if isinstance(job.get("employer"), dict) else {}
        company = (emp.get("name") or "").strip()
        wa = job.get("workplace_address") if isinstance(job.get("workplace_address"), dict) else {}
        location = ", ".join(
            p for p in (wa.get("municipality"), wa.get("region"), wa.get("country") or "Sweden") if p
        )
        url = _strip_utm(job.get("webpage_url") or "")
        job_id = str(job.get("id") or job.get("original_id") or url)
        posted = _parse_ts(job.get("publication_date"))
        row = _row(
            "jobtech:%s" % job_id,
            title,
            company,
            location,
            url,
            "jobtech",
            posted,
        )
        if row:
            out.append(row)
    return out


def fetch_jobtech():
    rows, seen = [], set()
    for q in _JOBTECH_QUERIES:
        url = (
            "https://jobsearch.api.jobtechdev.se/search?q=%s&limit=100"
            % q.replace(" ", "%20")
        )
        try:
            r = HTTP.get(
                url,
                timeout=40,
                headers={"User-Agent": UA, "Accept": "application/json"},
            )
            r.raise_for_status()
            payload = r.json() if hasattr(r, "json") else json.loads(r.text)
        except Exception as e:
            print("jobtech %s: failed (%s)" % (q, e), file=sys.stderr)
            continue
        for item in parse_jobtech_hits(payload):
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            rows.append(item)
    print("jobs jobtech: %s" % len(rows), file=sys.stderr)
    return rows


def fetch_board_feeds():
    """Fetch all wired P1 board feeds; best-effort per source."""
    incoming = []
    for name, fn in (
        ("wwr", fetch_wwr),
        ("himalayas", fetch_himalayas),
        ("jobicy", fetch_jobicy),
        ("arbeitnow", fetch_arbeitnow),
        ("justjoin", fetch_justjoin),
        ("dou", fetch_dou),
        ("jobtech", fetch_jobtech),
    ):
        try:
            got = fn()
            incoming.extend(got)
        except Exception as e:
            print("board_feeds %s: failed (%s)" % (name, e), file=sys.stderr)
    return incoming
