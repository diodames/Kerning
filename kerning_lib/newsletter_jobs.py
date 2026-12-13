"""Job links from curated newsletters: UX Jobs Weekly (Substack) + Design Scramble (beehiiv)."""

from __future__ import annotations

import hashlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode
from xml.etree import ElementTree as ET

from kerning_fetch import HTTP, UA, canonical
from kerning_lib.ats import europe_location
from kerning_lib.jobs import design_title
from kerning_lib.social_jobs import parse_job_url

UXJOBS_FEED = "https://uxjobs.substack.com/feed"
DESIGN_SCRAMBLE_HOME = "https://design-scramble.beehiiv.com/"
DESIGN_SCRAMBLE_SITEMAP = "https://design-scramble.beehiiv.com/sitemap.xml"

_UXJOBS_WEEKLY = re.compile(r"UX Jobs Weekly", re.I)
_CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}encoded"

# Country / region markers that count as Europe for newsletter rows.
_EU_HINT = re.compile(
    r"(🇨🇿|🇵🇱|🇪🇺|🇩🇪|🇳🇱|🇬🇧|🇪🇸|🇵🇹|🇫🇷|🇮🇪|🇦🇹|🇧🇪|🇸🇪|🇩🇰|🇳🇴|🇫🇮|🇨🇭|"
    r"🇭🇺|🇷🇴|🇭🇷|🇸🇰|🇸🇮|🇬🇷|🇧🇬|🇪🇪|🇱🇻|🇱🇹|🇱🇺|🇮🇹|"
    r"\b(europe|emea|czechia|czech|prague|brno|poland|warsaw|wroclaw|"
    r"germany|berlin|munich|hamburg|netherlands|amsterdam|london|uk|"
    r"united kingdom|ireland|dublin|france|paris|spain|barcelona|madrid|"
    r"portugal|lisbon|lisboa|sweden|stockholm|denmark|copenhagen|"
    r"norway|oslo|finland|helsinki|switzerland|zurich|austria|vienna|"
    r"belgium|brussels|italy|milan|romania|bucharest|hungary|budapest|"
    r"slovakia|croatia|estonia|latvia|lithuania|remote\s*(in\s*)?eu)\b)",
    re.I,
)
_US_HINT = re.compile(
    r"(🇺🇸|\bUS\b|#US\b|\bUSA\b|united states|san francisco|new york|"
    r"bay area|remote[- ]?nationwide|\billinois\b|\bcalifornia\b)",
    re.I,
)

_HREF = re.compile(
    r'<a[^>]+href=["\'](https?://[^"\']+)["\'][^>]*>(.*?)</a>',
    re.I | re.S,
)
_BARE_URL = re.compile(r"https?://[^\s<>\"']+")
_SKIP_HOST = re.compile(
    r"(substack\.com|beehiiv\.com|twitter\.com|x\.com|facebook\.com|"
    r"instagram\.com|youtube\.com|linkedin\.com/in/|mailto:)",
    re.I,
)
_POST_PATH = re.compile(r'href="(/p/[^"#?]+)"', re.I)


def _strip_html(html):
    text = unescape(html or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|li|h\d|div|tr)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _clean_url(url):
    url = unescape(url or "").strip()
    url = url.replace("&amp;", "&")
    url = url.rstrip(").,;]\">'")
    try:
        parts = urlparse(url)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    host = parts.netloc.lower()
    if host.startswith("www."):
        host_cmp = host[4:]
    else:
        host_cmp = host
    # Only skip newsletter / social hosts — never match utm_source=beehiiv.com.
    if _SKIP_HOST.search(host_cmp) or host_cmp.endswith("beehiiv.com"):
        return ""
    if "linkedin.com" in host_cmp and "/in/" in (parts.path or ""):
        return ""
    # Drop tracking query junk but keep gh_jid / job ids.
    q = parse_qs(parts.query, keep_blank_values=False)
    keep = {}
    for k, v in q.items():
        kl = k.lower()
        if kl.startswith("utm_") or kl in ("source", "ref", "fbclid", "mc_cid", "mc_eid"):
            continue
        keep[k] = v
    query = urlencode(keep, doseq=True)
    return urlunparse((parts.scheme, parts.netloc, parts.path, "", query, ""))


def _europe_context(text, url=""):
    blob = "%s %s" % (text or "", url or "")
    if _US_HINT.search(blob) and not _EU_HINT.search(blob):
        return False
    if _EU_HINT.search(blob):
        return True
    # Unknown location: keep only if URL already looks EU (handled elsewhere).
    return False


def _parse_pub(text):
    if not text:
        return time.time()
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text.strip(), fmt)
            return dt.replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return time.time()


def _company_from_title(title):
    # "Senior Product Designer - Gen Digital" / "… at LEGO"
    t = (title or "").strip()
    for sep in (" - ", " – ", " — ", " at ", " @ "):
        if sep in t:
            right = t.rsplit(sep, 1)[-1].strip()
            if 1 < len(right) < 80 and not right.lower().startswith("http"):
                return right[:120]
    return ""


def _generic_row(url, title, source, posted_at, location=""):
    title = (title or "").strip()
    if not title or not design_title(title):
        return None
    if not url:
        return None
    digest = hashlib.sha1(canonical(url).encode("utf-8")).hexdigest()[:12]
    return {
        "id": "%s:%s" % (source, digest),
        "title": title[:180],
        "company": _company_from_title(title),
        "location": (location or "")[:160],
        "url": url,
        "source": source,
        "posted_at": float(posted_at or time.time()),
    }


def _row_from_link(url, title, source, posted_at, location=""):
    url = _clean_url(url)
    if not url:
        return None
    item = parse_job_url(url, title_hint=title, posted_at=posted_at)
    if item:
        if location and not item.get("location"):
            item["location"] = location[:160]
        # Tag provenance for non-ATS clarity while keeping ATS ids for dedupe.
        if item["source"] in ("greenhouse", "ashby", "lever", "linkedin"):
            if title and design_title(title):
                item["title"] = title[:180]
            if not item.get("company"):
                item["company"] = _company_from_title(title)
            return item
    return _generic_row(url, title, source, posted_at, location=location)


_TITLE_NEAR_URL = re.compile(
    r"(?P<title>(?:Product|UX|UI|Brand|Visual|Graphic|Web|Service|Content|"
    r"Creative|Design|Interaction|Staff|Senior|Lead|Head|Principal|"
    r"Junior|Mid|"
    r"UX/?UI|UI/?UX)[^|]{2,140}?)"
    r"\s*$",
    re.I,
)


def _merge_title_url_lines(text):
    """Join a title line with the following URL-only line."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    merged = []
    i = 0
    while i < len(lines):
        if (
            i + 1 < len(lines)
            and lines[i + 1].startswith("http")
            and "http" not in lines[i]
        ):
            merged.append(lines[i] + " " + lines[i + 1])
            i += 2
        else:
            merged.append(lines[i])
            i += 1
    return merged


def extract_uxjobs_entries(html, posted_at=None):
    """Pull (title, url, location_hint) from one UX Jobs Weekly HTML body."""
    posted_at = posted_at or time.time()
    text = _strip_html(html)
    rows = []
    seen = set()

    def consider(title, url, window):
        title = (title or "").strip(" -–—|")
        url = _clean_url(url)
        if not url or not title or not design_title(title):
            return
        if not _europe_context(window or title, url):
            return
        key = canonical(url)
        if not key or key in seen:
            return
        seen.add(key)
        loc = ""
        tags = re.findall(r"#[\w+-]+", window or "")
        if tags:
            loc = " ".join(tags[:6])
        rows.append((title, url, loc))

    # Prefer <a href> labels when the anchor text is the role title.
    for m in _HREF.finditer(html or ""):
        url = m.group(1)
        label = _strip_html(m.group(2))
        if not label or "http" in label.lower() or len(label) > 160:
            continue
        # Local context only: label itself (flags usually sit in surrounding text
        # on the same merged line — handled below for bare URLs).
        consider(label, url, label)

    # One listing per merged line so US rows don't inherit earlier EU flags.
    for line in _merge_title_url_lines(text):
        if "http" not in line:
            continue
        for um in _BARE_URL.finditer(line):
            url = um.group(0)
            window = line[: um.start()]
            tm = _TITLE_NEAR_URL.search(window)
            if not tm:
                continue
            consider(tm.group("title"), url, line)

    out = []
    for title, url, loc in rows:
        item = _row_from_link(url, title, "uxjobs", posted_at, location=loc)
        if item:
            out.append(item)
    return out


def fetch_uxjobs(max_issues=3):
    """Fetch recent UX Jobs Weekly issues from Substack RSS."""
    try:
        r = HTTP.get(
            UXJOBS_FEED,
            timeout=45,
            headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml"},
        )
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:
        print("uxjobs feed failed (%s)" % e, file=sys.stderr)
        return []

    channel = root.find("channel")
    if channel is None:
        return []

    issues = []
    for item in channel.findall("item"):
        title = (item.findtext("title") or "").strip()
        if not _UXJOBS_WEEKLY.search(title):
            continue
        content = ""
        for child in item:
            if child.tag == _CONTENT_NS or child.tag.endswith("encoded"):
                content = child.text or ""
                break
        if not content or len(content) < 200:
            continue
        issues.append((title, content, _parse_pub(item.findtext("pubDate"))))
        if len(issues) >= max_issues:
            break

    rows, seen = [], set()
    for issue_title, content, ts in issues:
        for item in extract_uxjobs_entries(content, posted_at=ts):
            if item["id"] in seen:
                continue
            # Soft Europe check on location field too.
            loc = item.get("location") or ""
            if loc and not europe_location(loc) and not _europe_context(loc):
                if not _europe_context(item.get("title") or ""):
                    continue
            seen.add(item["id"])
            rows.append(item)
    print(
        "jobs uxjobs: %s openings from %s issues" % (len(rows), len(issues)),
        file=sys.stderr,
    )
    return rows


def list_design_scramble_posts(home_html, limit=4):
    """Legacy homepage scrape — kept for tests / fallback."""
    paths = []
    seen = set()
    for m in _POST_PATH.finditer(home_html or ""):
        path = m.group(1)
        if path in seen:
            continue
        seen.add(path)
        paths.append("https://design-scramble.beehiiv.com" + path)
        if limit is not None and len(paths) >= limit:
            break
    return paths


def list_design_scramble_sitemap(xml_text, limit=None):
    """All /p/ post URLs from the beehiiv sitemap (full archive)."""
    paths, seen = [], set()
    for m in re.finditer(
        r"https://design-scramble\.beehiiv\.com/p/[^\s<>\"']+",
        xml_text or "",
        re.I,
    ):
        url = m.group(0).rstrip(").,;]'\"")
        key = url.lower()
        if key in seen:
            continue
        seen.add(key)
        paths.append(url)
        if limit is not None and len(paths) >= limit:
            break
    return paths


def extract_design_scramble_jobs(html, posted_at=None):
    posted_at = posted_at or time.time()
    rows = []
    seen = set()
    for m in _HREF.finditer(html or ""):
        url = _clean_url(m.group(1))
        label = unescape(_strip_html(m.group(2)))
        label = re.sub(r"\s+", " ", label).strip()
        if not url or not label or len(label) < 4:
            continue
        if not design_title(label):
            if not re.search(
                r"\b(creative director|creative lead|art director|"
                r"design manager|design master)\b",
                label,
                re.I,
            ):
                continue
        # Require an explicit Europe/DK signal; drop US-labeled rows.
        if _US_HINT.search(label) or re.search(r",\s*USA\b|\bUSA\b|\bUS\b", label):
            continue
        if not _EU_HINT.search(label):
            continue
        key = canonical(url)
        if not key or key in seen:
            continue
        # Skip bare search pages
        path = urlparse(url).path.rstrip("/")
        if path.endswith("/jobs") or path.endswith("/careers") or path.endswith("/search"):
            continue
        seen.add(key)
        item = _row_from_link(url, label, "designscramble", posted_at)
        if item:
            rows.append(item)
    return rows


def _fetch_scramble_post(url):
    try:
        r = HTTP.get(url, timeout=30, headers={"User-Agent": UA, "Accept": "text/html"})
        r.raise_for_status()
        return extract_design_scramble_jobs(r.text)
    except Exception as e:
        print("design scramble %s failed (%s)" % (url, e), file=sys.stderr)
        return []


def fetch_design_scramble(max_posts=None):
    """Scrape Design Scramble posts for design job links.

    Default max_posts=None uses the full beehiiv sitemap (~all archive).
    Pass a small int to limit (tests / quick runs). Falls back to the
    homepage listing when the sitemap is unavailable.
    """
    posts = []
    try:
        r = HTTP.get(
            DESIGN_SCRAMBLE_SITEMAP,
            timeout=45,
            headers={"User-Agent": UA, "Accept": "application/xml, text/xml"},
        )
        r.raise_for_status()
        posts = list_design_scramble_sitemap(r.text, limit=max_posts)
    except Exception as e:
        print("design scramble sitemap failed (%s)" % e, file=sys.stderr)

    if not posts:
        try:
            r = HTTP.get(
                DESIGN_SCRAMBLE_HOME,
                timeout=45,
                headers={"User-Agent": UA, "Accept": "text/html"},
            )
            r.raise_for_status()
            posts = list_design_scramble_posts(
                r.text, limit=max_posts if max_posts is not None else 12
            )
        except Exception as e:
            print("design scramble home failed (%s)" % e, file=sys.stderr)
            return []

    if not posts:
        print("design scramble: no posts found", file=sys.stderr)
        return []

    rows, seen = [], set()
    workers = 6 if (max_posts is None or max_posts > 8) else 3
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for got in ex.map(_fetch_scramble_post, posts):
            for item in got:
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                rows.append(item)
    print(
        "jobs designscramble: %s openings from %s posts" % (len(rows), len(posts)),
        file=sys.stderr,
    )
    return rows
