"""Harvest design job links from Bluesky (and optionally X) feeds.

Article collect treats Greenhouse / Lever / Ashby / LinkedIn as SOCIAL_JUNK.
Here those same URLs become Jobs-tab items — free signal on top of ATS boards.
"""

from __future__ import annotations

import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from kerning_fetch import (
    _author_feed,
    _bsky_title,
    _first,
    _tweet_ts,
    canonical,
    domain_of,
    load_bsky_accounts,
    load_accounts,
    run_apify,
    X_ACCOUNTS,
)
from kerning_lib.jobs import design_title

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_GH = re.compile(
    r"(?:boards|job-boards)\.greenhouse\.io/([^/]+)/jobs/(\d+)", re.I
)
_ASHBY = re.compile(
    r"jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]{8,})", re.I
)
_LEVER = re.compile(
    r"jobs\.lever\.co/([^/]+)/([0-9a-z-]{6,})", re.I
)
_LI = re.compile(
    r"(?:[\w-]+\.)?linkedin\.com/jobs/view/(?:[^/?#]*-)?(\d{6,})", re.I
)


def parse_job_url(url, title_hint="", posted_at=None, source_hint=""):
    """Turn a career-page or LinkedIn job URL into a jobs-store item, or None."""
    if not url or not str(url).startswith("http"):
        return None
    raw = str(url).strip()
    try:
        host = urlparse(raw).netloc.lower()
    except ValueError:
        return None
    if host.startswith("www."):
        host = host[4:]

    m = _GH.search(raw)
    if m:
        slug, job_id = m.group(1), m.group(2)
        title = (title_hint or "").strip() or ("Design role at %s" % slug)
        if title_hint and not design_title(title) and "design" not in title.lower():
            # Keep ATS URLs even with weak titles — boards are curated.
            pass
        return {
            "id": "greenhouse:%s:%s" % (slug.lower(), job_id),
            "title": title[:180],
            "company": slug.replace("-", " ").title(),
            "location": "",
            "url": "https://boards.greenhouse.io/%s/jobs/%s" % (slug, job_id),
            "source": "greenhouse",
            "posted_at": float(posted_at or time.time()),
        }

    m = _ASHBY.search(raw)
    if m:
        slug, job_id = m.group(1), m.group(2)
        title = (title_hint or "").strip() or ("Design role at %s" % slug)
        return {
            "id": "ashby:%s:%s" % (slug.lower(), job_id),
            "title": title[:180],
            "company": slug.replace("-", " ").title(),
            "location": "",
            "url": "https://jobs.ashbyhq.com/%s/%s" % (slug, job_id),
            "source": "ashby",
            "posted_at": float(posted_at or time.time()),
        }

    m = _LEVER.search(raw)
    if m:
        slug, job_id = m.group(1), m.group(2)
        title = (title_hint or "").strip() or ("Design role at %s" % slug)
        return {
            "id": "lever:%s:%s" % (slug.lower(), job_id),
            "title": title[:180],
            "company": slug.replace("-", " ").title(),
            "location": "",
            "url": "https://jobs.lever.co/%s/%s" % (slug, job_id),
            "source": "lever",
            "posted_at": float(posted_at or time.time()),
        }

    m = _LI.search(raw)
    if m:
        job_id = m.group(1)
        title = (title_hint or "").strip()
        if title and not design_title(title):
            return None
        if not title:
            title = "Design role"
        return {
            "id": "linkedin:%s" % job_id,
            "title": title[:180],
            "company": "",
            "location": "",
            "url": "https://www.linkedin.com/jobs/view/%s" % job_id,
            "source": "linkedin",
            "posted_at": float(posted_at or time.time()),
        }

    return None


def _is_job_host(host):
    h = (host or "").lower()
    if h.startswith("www."):
        h = h[4:]
    return (
        h.endswith("greenhouse.io")
        or h.endswith("ashbyhq.com")
        or h.endswith("lever.co")
        or h.endswith("linkedin.com")
    )


def _bsky_job_links(post):
    """Like _bsky_links, but keep career-board / LinkedIn job URLs."""
    found = []
    rec = post.get("record") or {}
    embed = post.get("embed") or rec.get("embed") or {}

    def add(url, title=""):
        if not url or not str(url).startswith("http"):
            return
        d = domain_of(url)
        if not d or not _is_job_host(d):
            return
        found.append((url, (title or "").strip()))

    def walk(obj):
        if isinstance(obj, dict):
            ext = obj.get("external")
            if isinstance(ext, dict) and ext.get("uri"):
                add(ext["uri"], ext.get("title") or "")
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(embed)
    for facet in rec.get("facets") or []:
        for feat in facet.get("features") or []:
            uri = feat.get("uri")
            if uri:
                add(uri)

    seen, out = set(), []
    for url, title in found:
        key = canonical(url)
        if key and key not in seen:
            seen.add(key)
            out.append((url, title))
    return out


def fetch_bluesky_jobs(days=2, accounts=None):
    """Scan watched Bluesky feeds for job-board links."""
    if accounts is None:
        path = os.path.join(_ROOT, "bsky-accounts.txt")
        accounts = load_bsky_accounts(path) if os.path.exists(path) else []
    if not accounts:
        print("bluesky jobs: no accounts, skipping", file=sys.stderr)
        return []

    def one(actor):
        return actor, _author_feed(actor, days)

    feeds = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for actor, posts in ex.map(one, accounts):
            feeds[actor] = posts

    rows, seen = [], set()
    for actor, posts in feeds.items():
        for post, ts in posts:
            for url, card_title in _bsky_job_links(post):
                title = card_title or _bsky_title(post, card_title)
                item = parse_job_url(url, title_hint=title, posted_at=ts)
                if not item or item["id"] in seen:
                    continue
                # Prefer design-looking titles; keep ATS board URLs either way.
                if item["source"] == "linkedin" and not design_title(item["title"]):
                    continue
                seen.add(item["id"])
                rows.append(item)
    print("bluesky jobs: %s openings from feeds" % len(rows), file=sys.stderr)
    return rows


def _tweet_job_urls(tweet):
    found = []
    ent = _first(tweet, "entities", default={}) or {}
    for u in (ent.get("urls") or []):
        if isinstance(u, dict):
            link = _first(u, "expanded_url", "unwound_url", "url")
            if link:
                found.append(link)
    for key in ("expandedUrl", "outboundLink", "link"):
        if isinstance(tweet.get(key), str):
            found.append(tweet[key])
    text = _first(tweet, "text", "full_text", "fullText", default="") or ""
    found += re.findall(r"https?://[^\s\"'<>]+", text)
    out = []
    for link in found:
        d = domain_of(link)
        if d and _is_job_host(d):
            out.append(link)
    return out


def fetch_x_jobs(days=2, accounts=None, max_items=200):
    """Optional: skim job-board links from the watched X accounts via Apify."""
    if not os.environ.get("APIFY_TOKEN"):
        print("x jobs: no APIFY_TOKEN set, skipping", file=sys.stderr)
        return []
    if accounts is None:
        path = os.path.join(_ROOT, "accounts.txt")
        accounts = load_accounts(path) if os.path.exists(path) else list(X_ACCOUNTS)
    if not accounts:
        return []

    # Keep the query small — jobs are a side channel, not a second full X pass.
    accounts = accounts[:40]
    queries = [
        " OR ".join("from:%s" % h for h in accounts[i:i + 14]) + " filter:links"
        for i in range(0, len(accounts), 14)
    ][:3]
    try:
        tweets = run_apify(queries, days, max_items)
    except Exception as e:
        print("x jobs: apify run failed (%s)" % e, file=sys.stderr)
        return []
    if not tweets:
        print("x jobs: actor returned nothing", file=sys.stderr)
        return []

    rows, seen = [], set()
    for t in tweets:
        ts = _tweet_ts(t)
        text = (_first(t, "text", "full_text", "fullText", default="") or "").strip()
        for url in _tweet_job_urls(t):
            item = parse_job_url(url, title_hint=text[:140], posted_at=ts)
            if not item or item["id"] in seen:
                continue
            if item["source"] == "linkedin" and not design_title(item["title"]):
                # Tweet text is rarely a clean title — still keep ATS URLs.
                if "design" not in text.lower() and "hiring" not in text.lower():
                    continue
            seen.add(item["id"])
            if not design_title(item["title"]) and item["source"] != "linkedin":
                # Use a cleaner fallback when the tweet body is the title.
                company = item.get("company") or "company"
                item["title"] = "Design role at %s" % company
            rows.append(item)
    print("x jobs: %s openings from %s tweets" % (len(rows), len(tweets)), file=sys.stderr)
    return rows
