"""Extra Europe / remote-design boards from the Kerning sources sheet.

P1 Getro portfolio HTML (Next.js payload) plus P2 boards with a stable RSS
or server-rendered listing. US-only and non-design rows are dropped.
"""

from __future__ import annotations

import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from html import unescape

from kerning_fetch import HTTP, UA
from kerning_lib.ats import europe_location
from kerning_lib.board_feeds import _parse_ts, _row, _xml_text
from kerning_lib.jobs import design_title

GETRO_BOARDS = (
    "https://jobs.mmc.vc/jobs?job_functions=Design",
)
DRIBBBLE_RSS = "https://dribbble.com/jobs.rss"
UIUX_URL = "https://uiuxjobsboard.com/design-jobs/remote-europe"
WELOVE_URL = "https://weloveproduct.co/design-jobs-remote-europe"

# Dribbble RSS has no location query; drop items older than this.
_DRIBBBLE_MAX_AGE_DAYS = 45

_NEXT_DATA = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.S,
)
_DRIBBBLE_TITLE = re.compile(
    r"^(?P<company>.+?) is hiring for a position of (?P<title>.+?) in (?P<location>.+)$",
    re.I,
)
_EU_HINT = re.compile(
    r"\b("
    r"europe|european|emea|\beu\b|uk\b|u\.k\.|united kingdom|england|scotland|"
    r"wales|ireland|germany|berlin|munich|france|paris|spain|barcelona|madrid|"
    r"portugal|lisbon|netherlands|amsterdam|sweden|stockholm|denmark|"
    r"copenhagen|norway|oslo|finland|helsinki|poland|warsaw|prague|czech|"
    r"czechia|austria|vienna|switzerland|zurich|italy|milan|rome|belgium|"
    r"brussels|dublin|ukraine|kyiv|portugal|romania|hungary|greece|"
    r"croatia|slovakia|slovenia|estonia|latvia|lithuania|luxembourg|"
    r"iceland|norway|denmark|sweden|finland"
    r")\b",
    re.I,
)
_US_HINT = re.compile(
    r"\b(united states|u\.s\.a?\.?|usa|canada|new york|nyc|san francisco|"
    r"los angeles|seattle|austin|chicago|boston|denver|menlo park|"
    r"columbia,?\s+mo)\b|,\s*(NY|CA|TX|WA|MA|IL|CO|MO|FL|GA)\b",
    re.I,
)
_UIUX_CARD = re.compile(
    r'href="(/job/\d+[^"]*)"'
    r"[\s\S]{0,500}?"
    r'<span>([^<]+)<span class="text-base text-faint[^"]*">\s*is hiring'
    r"[\s\S]{0,500}?"
    r'font-bold">([^<]+)',
    re.I,
)
_LDJSON = re.compile(
    r'<script type="application/ld\+json">(.*?)</script>',
    re.S,
)
_DESIGNISH = re.compile(
    r"\b(designer|designers|design\s+engineer|design\s+specialist)\b",
    re.I,
)
_SLUG_ID = re.compile(r"^[a-z0-9]{4,10}$")


def _board_design(title):
    if design_title(title):
        return True
    return bool(_DESIGNISH.search(title or ""))


def _explicit_europe(location):
    text = location or ""
    if _US_HINT.search(text) and not _EU_HINT.search(text):
        return False
    return bool(_EU_HINT.search(text))


def _slugify(text):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (text or "").lower())).strip("-")


def _welove_company(title, url):
    slug = (url or "").rstrip("/").split("/")[-1]
    prefix = _slugify(title)
    if not slug.startswith(prefix + "-"):
        return ""
    parts = slug[len(prefix) + 1 :].split("-")
    if parts and _SLUG_ID.match(parts[-1]) and re.search(r"\d", parts[-1]):
        parts = parts[:-1]
    name = " ".join(p for p in parts if p).strip()
    return name.title() if name else ""


def parse_getro(html):
    """Design jobs from a Getro board's __NEXT_DATA__ payload."""
    out, seen = [], set()
    match = _NEXT_DATA.search(html or "")
    if not match:
        return out
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return out
    found = (
        (data.get("props") or {})
        .get("pageProps", {})
        .get("initialState", {})
        .get("jobs", {})
        .get("found")
    )
    if not isinstance(found, list):
        return out
    for job in found:
        if not isinstance(job, dict):
            continue
        title = (job.get("title") or "").strip()
        if not design_title(title):
            continue
        org = job.get("organization") if isinstance(job.get("organization"), dict) else {}
        company = (org.get("name") or "").strip()
        details = job.get("locationDetails") or []
        names = [
            d.get("name") for d in details if isinstance(d, dict) and d.get("name")
        ]
        if not names:
            names = [str(x) for x in (job.get("searchableLocations") or []) if x]
        location = ", ".join(names[:6])
        blob = "%s %s" % (location, " ".join(job.get("searchableLocations") or []))
        if blob.strip() and not europe_location(blob):
            continue
        url = (job.get("url") or "").strip()
        if not url.startswith("http"):
            continue
        key = url.split("?")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        posted = job.get("createdAt") or time.time()
        row = _row(
            "getro:%s" % (job.get("id") or key),
            title,
            company,
            location or "Europe",
            url,
            "getro",
            posted,
        )
        if row:
            out.append(row)
    return out


def parse_dribbble_rss(xml_text, now=None):
    """Europe-located Dribbble jobs. Bare 'Remote' and US cities are dropped."""
    now = time.time() if now is None else float(now)
    out = []
    try:
        root = ET.fromstring(xml_text or "")
    except ET.ParseError:
        return out
    max_age = _DRIBBBLE_MAX_AGE_DAYS * 86400
    for item in root.findall(".//item"):
        raw_title = unescape(_xml_text(item, "title"))
        match = _DRIBBBLE_TITLE.match(raw_title.strip())
        if not match:
            continue
        company = match.group("company").strip()
        title = match.group("title").strip()
        location = match.group("location").strip()
        if not _board_design(title) or not _explicit_europe(location):
            continue
        posted = _parse_ts(_xml_text(item, "pubDate"))
        if now - posted > max_age:
            continue
        link = (_xml_text(item, "link") or _xml_text(item, "guid")).split("?")[0]
        slug = link.rstrip("/").split("/")[-1] or link
        row = _row(
            "dribbble:%s" % slug,
            title,
            company,
            location,
            link,
            "dribbble",
            posted,
        )
        if row:
            out.append(row)
    return out


def parse_uiux_jobs(html):
    """Remote Europe cards on uiuxjobsboard.com."""
    out, seen = [], set()
    for match in _UIUX_CARD.finditer(html or ""):
        path, company, title = match.group(1), unescape(match.group(2)).strip(), unescape(match.group(3)).strip()
        if not _board_design(title):
            continue
        job_id = path.split("/")[-1].split("-")[0]
        if not job_id or job_id in seen:
            continue
        seen.add(job_id)
        url = "https://uiuxjobsboard.com" + path.split("?")[0]
        row = _row(
            "uiux:%s" % job_id,
            title,
            company,
            "Remote, Europe",
            url,
            "uiuxjobs",
            time.time(),
        )
        if row:
            out.append(row)
    return out


def parse_welove(html):
    """ItemList on weloveproduct.co design / remote-Europe page."""
    out, seen = [], set()
    for block in _LDJSON.findall(html or ""):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "CollectionPage":
                continue
            main = node.get("mainEntity") if isinstance(node.get("mainEntity"), dict) else {}
            for el in main.get("itemListElement") or []:
                if not isinstance(el, dict):
                    continue
                title = unescape((el.get("name") or "")).strip()
                url = (el.get("url") or "").strip()
                if not _board_design(title) or not url.startswith("http"):
                    continue
                slug = url.rstrip("/").split("/")[-1]
                if slug in seen:
                    continue
                seen.add(slug)
                row = _row(
                    "welove:%s" % slug,
                    title,
                    _welove_company(title, url),
                    "Remote, Europe",
                    url,
                    "weloveproduct",
                    time.time(),
                )
                if row:
                    out.append(row)
    return out


def _fetch_text(url):
    r = HTTP.get(url, timeout=45, headers={"User-Agent": UA, "Accept": "*/*"})
    r.raise_for_status()
    return r.text


def fetch_getro():
    rows, seen = [], set()
    for url in GETRO_BOARDS:
        try:
            html = _fetch_text(url)
        except Exception as e:
            print("getro %s: failed (%s)" % (url, e), file=sys.stderr)
            continue
        for item in parse_getro(html):
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            rows.append(item)
    print("jobs getro: %s" % len(rows), file=sys.stderr)
    return rows


def fetch_dribbble():
    try:
        xml_text = _fetch_text(DRIBBBLE_RSS)
        rows = parse_dribbble_rss(xml_text)
    except Exception as e:
        print("dribbble: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs dribbble: %s Europe" % len(rows), file=sys.stderr)
    return rows


def fetch_uiux():
    try:
        html = _fetch_text(UIUX_URL)
        rows = parse_uiux_jobs(html)
    except Exception as e:
        print("uiux jobs: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs uiux: %s" % len(rows), file=sys.stderr)
    return rows


def fetch_welove():
    try:
        html = _fetch_text(WELOVE_URL)
        rows = parse_welove(html)
    except Exception as e:
        print("weloveproduct: failed (%s)" % e, file=sys.stderr)
        return []
    print("jobs weloveproduct: %s" % len(rows), file=sys.stderr)
    return rows


def fetch_sheet_sources():
    """Best-effort fetch of the sheet boards wired above."""
    incoming = []
    for name, fn in (
        ("getro", fetch_getro),
        ("dribbble", fetch_dribbble),
        ("uiux", fetch_uiux),
        ("welove", fetch_welove),
    ):
        try:
            incoming.extend(fn())
        except Exception as e:
            print("sheet_sources %s: failed (%s)" % (name, e), file=sys.stderr)
    return incoming
