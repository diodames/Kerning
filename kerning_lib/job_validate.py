"""Probe job apply URLs: drop dead, keep unverifiable with a status badge.

- Greenhouse / Lever / Ashby → public JSON APIs
- Workday → CXS search by requisition id
- Soft 404s → redirect path + hard-closed HTML
- Bot walls (403 / Cloudflare) → optional Apify browser probe when
  APIFY_TOKEN is set; otherwise status=unverified
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import urlparse

from kerning_fetch import HTTP, UA, canonical, run_apify_actor

_SKIP_SOURCES = frozenset({"startupjobs"})
_DEAD_STATUS = frozenset({404, 410, 451})
_UNVERIFIED_STATUS = frozenset({401, 403, 429})
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
# website-content-crawler works on free/paid plans that block older scrapers.
APIFY_JOB_PROBE_ACTOR = "apify~website-content-crawler"
DEAD_URL_TTL_DAYS = 90

_GH = re.compile(
    r"(?:boards|job-boards)(?:[\w.-]*)\.greenhouse\.io/([^/]+)/jobs/(\d+)",
    re.I,
)
_GH_EMBED = re.compile(r"[?&]gh_jid=(\d+)", re.I)
_ASHBY = re.compile(r"jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]{8,})", re.I)
_LEVER = re.compile(
    r"jobs(?:[\w.-]*)\.lever\.co/([^/]+)/([0-9a-z-]{6,})", re.I
)
_WORKDAY = re.compile(
    r"(https://([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com)"
    r"/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/([^?#]+)",
    re.I,
)
_WD_REQ = re.compile(r"(R-\d+(?:-\d+)?)\s*$", re.I)
_DROPBOX_JOBS = re.compile(r"dropbox\.jobs/[^?/]+/jobs/(\d+)", re.I)
_ORACLE = re.compile(
    r"(https://[^/]+\.oraclecloud\.(?:eu|com))"
    r".*?/sites/([^/]+)/jobs/(?:preview/)?(\d+)",
    re.I,
)
_LINKEDIN = re.compile(
    r"linkedin\.com/jobs/view/(?:[^/?#]*-)?(\d{6,})", re.I
)
_AMAZON = re.compile(r"amazon\.jobs(?:/[^/?#]+)?/jobs/(\d+)", re.I)
_CSJ = re.compile(r"civilservicejobs\.service\.gov\.uk", re.I)
_CSJ_CHALLENGE = (
    "https://www.civilservicejobs.service.gov.uk/csr/index.cgi?ProtectCaptcha=1"
)
_GENERIC_CAREERS = re.compile(
    r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:careers(?:/home)?)?/?$",
    re.I,
)

_DEAD_PATH = re.compile(
    r"("
    r"job-not-found|/not-found|position-closed|/404\b|error404|"
    r"job-closed|no-longer-available|posting-not-found|eccoerrorpage"
    r")",
    re.I,
)
_HARD_CLOSED = re.compile(
    r"("
    r"might have closed|"
    r"has been removed|"
    r"job posting you.?re looking for|"
    r"no longer accepting applications|"
    r"this position is no longer available|"
    r"the position is not online|"
    r"position is not online|"
    r"job board you were viewing is no longer active|"
    r"this job has closed or been withdrawn|"
    r"cannot view job|"
    r"your search matched no jobs"
    r")",
    re.I,
)
_CLOSED_HTML = re.compile(
    r"("
    r"no longer (?:available|accepting|active)|"
    r"job (?:board )?(?:you were viewing )?(?:is )?(?:closed|expired|not found)|"
    r"position (?:has been )?filled|"
    r"position is not online|"
    r"this (?:job|role|posting|position) (?:is )?(?:closed|no longer)|"
    r"page not found|"
    r"we couldn.?t find (?:this|that) (?:job|page)|"
    r"sorry,? this job|"
    r"job not found"
    r")",
    re.I,
)
_LOOKS_OPEN = re.compile(
    r"("
    r"apply (?:now|for this)|"
    r"submit (?:your )?application|"
    r"job description|"
    r"about the (?:role|job)|"
    r"what you.?ll (?:do|bring)"
    r")",
    re.I,
)
_BOT_WALL = re.compile(
    r"(just a moment|cf-browser-verification|attention required|"
    r"enable javascript and cookies|checking your browser|"
    r"quick check needed)",
    re.I,
)


def needs_url_check(item):
    if not isinstance(item, dict):
        return False
    if (item.get("source") or "") in _SKIP_SOURCES:
        return False
    url = (item.get("url") or "").strip()
    return url.startswith("http")


def dead_url_key(url):
    return canonical(url) or (url or "").strip()


def prune_dead_urls(dead_map, now=None, days=DEAD_URL_TTL_DAYS):
    """Drop denylist entries older than TTL. Returns cleaned dict."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cutoff = now.timestamp() - float(days) * 86400
    out = {}
    for url, stamp in (dead_map or {}).items():
        if not url:
            continue
        try:
            ts = datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            ).timestamp()
        except ValueError:
            continue
        if ts >= cutoff:
            out[url] = stamp
    return out


def remember_dead(dead_map, urls, now=None):
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    out = dict(dead_map or {})
    for url in urls or []:
        key = dead_url_key(url)
        if key:
            out[key] = stamp
    return prune_dead_urls(out, now=now)


def is_denylisted(url, dead_map):
    key = dead_url_key(url)
    return bool(key and key in (dead_map or {}))


def _dbg(hypothesis_id, location, message, data):
    # #region agent log
    try:
        import json as _json
        with open(
            "/Users/diodames/git-local/Design digest/.cursor/debug-49c8d4.log",
            "a",
            encoding="utf-8",
        ) as _fh:
            _fh.write(
                _json.dumps(
                    {
                        "sessionId": "49c8d4",
                        "hypothesisId": hypothesis_id,
                        "location": location,
                        "message": message,
                        "data": data,
                        "timestamp": int(time.time() * 1000),
                    }
                )
                + "\n"
            )
    except Exception:
        pass
    # #endregion


def _path_job_ids(url):
    parsed = urlparse(url or "")
    blob = " ".join((parsed.path or "", parsed.query or "", parsed.fragment or ""))
    return set(re.findall(r"\d{6,}", blob))


def classify_response(status, body="", final_url="", orig_url=""):
    """Return 'dead', 'unverified', or 'ok'."""
    if status in _DEAD_STATUS:
        return "dead"
    if final_url and _DEAD_PATH.search(final_url):
        return "dead"
    if body and _HARD_CLOSED.search(body):
        return "dead"
    if status in _UNVERIFIED_STATUS:
        return "unverified"
    if status >= 500 or status == 0:
        return "unverified"
    if orig_url and final_url:
        orig = urlparse(orig_url)
        final = urlparse(final_url)
        if (
            orig.netloc
            and final.netloc
            and orig.netloc.lower() != final.netloc.lower()
        ):
            oids = _path_job_ids(orig_url)
            fids = _path_job_ids(final_url)
            lost_job = bool(oids) and not (oids & fids)
            generic = bool(_GENERIC_CAREERS.match(final.path or "/"))
            if lost_job and (generic or not _LOOKS_OPEN.search(body or "")):
                return "dead"
    if status == 200 and body:
        if _BOT_WALL.search(body):
            return "unverified"
        if _CLOSED_HTML.search(body) and not _LOOKS_OPEN.search(body):
            return "dead"
    if 200 <= status < 400:
        return "ok"
    return "unverified"


def _check_greenhouse(url):
    slug = jid = None
    m = _GH.search(url)
    if m:
        slug, jid = m.group(1), m.group(2)
    else:
        dm = _DROPBOX_JOBS.search(url)
        if dm:
            slug, jid = "dropbox", dm.group(1)
        else:
            return None
    try:
        r = HTTP.get(
            "https://boards-api.greenhouse.io/v1/boards/%s/jobs/%s" % (slug, jid),
            timeout=12,
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        if r.status_code == 404:
            return "dead"
        if r.status_code == 200:
            return "ok"
        return "unverified"
    except Exception:
        return "unverified"


def _check_lever(url):
    m = _LEVER.search(url)
    if not m:
        return None
    slug, jid = m.group(1), m.group(2)
    try:
        r = HTTP.get(
            "https://api.lever.co/v0/postings/%s/%s" % (slug, jid),
            timeout=12,
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        if r.status_code == 404:
            return "dead"
        if r.status_code == 200:
            return "ok"
        return "unverified"
    except Exception:
        return "unverified"


def _check_ashby(url):
    m = _ASHBY.search(url)
    if not m:
        return None
    slug, jid = m.group(1), m.group(2)
    try:
        r = HTTP.get(
            "https://api.ashbyhq.com/posting-api/job-board/%s" % slug,
            timeout=15,
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        if r.status_code == 404:
            return "dead"
        if r.status_code != 200:
            return "unverified"
        jobs = (r.json() or {}).get("jobs") or []
        ids = {str(j.get("id") or j.get("jobId") or "") for j in jobs}
        return "ok" if jid in ids else "dead"
    except Exception:
        return "unverified"


def _check_workday(url):
    m = _WORKDAY.search(url)
    if not m:
        return None
    base, tenant, site, jobpath = m.group(1), m.group(2), m.group(3), m.group(4)
    req = _WD_REQ.search(jobpath.rstrip("/"))
    query = req.group(1) if req else jobpath.rstrip("/").rsplit("/", 1)[-1]
    if not query or len(query) < 4:
        return "unverified"
    api = "%s/wday/cxs/%s/%s/jobs" % (base, tenant, site)
    try:
        r = HTTP.post(
            api,
            json={
                "appliedFacets": {},
                "limit": 20,
                "offset": 0,
                "searchText": query,
            },
            timeout=15,
            headers={
                "User-Agent": _BROWSER_UA,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        if r.status_code != 200:
            return "unverified"
        data = r.json() or {}
        total = int(data.get("total") or 0)
        if total <= 0:
            return "dead"
        needle = query.lower()
        path_l = jobpath.lower()
        for j in data.get("jobPostings") or []:
            ext = (j.get("externalPath") or "").lower()
            if needle in ext or path_l in ext or ext.endswith(path_l.split("/")[-1]):
                return "ok"
        if req:
            return "dead"
        return "unverified"
    except Exception:
        return "unverified"


def _check_amazon(url):
    """amazon.jobs 301s to AtoZ. Closed roles keep a generic Candidate Hub title."""
    m = _AMAZON.search(url)
    if not m:
        return None
    jid = m.group(1)
    try:
        r = HTTP.get(
            "https://atoz.amazon/en-us/jobs/job/%s" % jid,
            timeout=20,
            allow_redirects=True,
            headers={
                "User-Agent": _BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            },
        )
        if r.status_code in (404, 410):
            verdict = "dead"
            title = ""
        elif r.status_code != 200:
            verdict = "unverified"
            title = ""
        else:
            body = r.text or ""
            tm = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
            title = re.sub(r"\s+", " ", tm.group(1)).strip() if tm else ""
            if re.match(r"job details\s*[-–]\s*candidate hub", title, re.I):
                verdict = "dead"
            elif jid in title or re.search(r"job\s*id\s*:", title, re.I):
                verdict = "ok"
            else:
                verdict = classify_response(
                    200, body, final_url=str(r.url or url), orig_url=url
                )
        # #region agent log
        _dbg(
            "B",
            "job_validate.py:_check_amazon",
            "amazon atoz",
            {
                "jid": jid,
                "status": int(r.status_code or 0),
                "title": (title or "")[:120],
                "verdict": verdict,
            },
        )
        # #endregion
        return verdict
    except Exception:
        return "unverified"


def _check_oracle(url):
    """Oracle HCM Candidate Experience — SPA HTML always 200; use REST details."""
    m = _ORACLE.search(url)
    if not m:
        return None
    base, site, job_id = m.group(1), m.group(2), m.group(3)
    api = (
        "%s/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
        "?expand=all&onlyData=true&finder=ById;Id=%s,siteNumber=%s"
        % (base, job_id, site)
    )
    try:
        r = HTTP.get(
            api,
            timeout=20,
            headers={"User-Agent": _BROWSER_UA, "Accept": "application/json"},
        )
        if r.status_code == 404:
            return "dead"
        if r.status_code != 200:
            return "unverified"
        data = r.json() or {}
        items = data.get("items")
        if isinstance(items, list) and len(items) == 0:
            return "dead"
        if isinstance(items, list) and items:
            return "ok"
        return "unverified"
    except Exception:
        return "unverified"


def _linkedin_guest_live(body):
    body = body or ""
    return (
        "top-card-layout__title" in body
        or "topcard__title" in body
        or "show-more-less-html" in body
        or "description__text" in body
    )


def _check_linkedin(url):
    """LinkedIn guest posting API; 429 falls through to the public view."""
    m = _LINKEDIN.search(url)
    if not m:
        return None
    jid = m.group(1)
    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    }
    try:
        r = HTTP.get(
            "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/%s" % jid,
            timeout=15,
            headers=headers,
            allow_redirects=True,
        )
        if r.status_code == 404:
            return "dead"
        if r.status_code == 200:
            body = r.text or ""
            if _HARD_CLOSED.search(body):
                return "dead"
            if _linkedin_guest_live(body):
                return "ok"
            # Empty guest shell — try public view next.
        elif r.status_code not in (401, 403, 429):
            return "unverified"
        # 401 / 403 / 429: guest is blocked; the public view can still work.
    except Exception:
        pass
    try:
        r = HTTP.get(
            "https://www.linkedin.com/jobs/view/%s" % jid,
            timeout=15,
            headers=headers,
            allow_redirects=True,
        )
        if r.status_code == 404:
            return "dead"
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            return "unverified"
        if r.status_code != 200:
            return "unverified"
        body = r.text or ""
        if _HARD_CLOSED.search(body):
            return "dead"
        if "page not found" in body.lower() and "top-card-layout__title" not in body:
            return "dead"
        if _linkedin_guest_live(body) or "jobs-details" in body.lower():
            return "ok"
        return "unverified"
    except Exception:
        return "unverified"


def _altcha_number(challenge):
    """ALTCHA proof-of-work: sha512(salt + number) equals the challenge."""
    salt = str((challenge or {}).get("salt") or "")
    target = str((challenge or {}).get("challenge") or "")
    if not salt or not target:
        return None
    limit = int((challenge or {}).get("maxnumber") or 0)
    for n in range(limit + 1):
        digest = hashlib.sha512((salt + str(n)).encode()).hexdigest()
        if digest == target:
            return n
    return None


def _csj_past_wall(url, wall_html):
    """Civil Service Jobs answers bots with ALTCHA. Solve it and read the page."""
    token_m = re.search(
        r'name="originalRequestToken"\s+value="([^"]+)"', wall_html or ""
    )
    if not token_m:
        return ""
    challenge = HTTP.get(
        _CSJ_CHALLENGE,
        timeout=20,
        headers={"User-Agent": _BROWSER_UA, "Accept": "application/json"},
    )
    if challenge.status_code != 200:
        return ""
    data = challenge.json() or {}
    number = _altcha_number(data)
    if number is None:
        return ""
    payload = {
        "algorithm": data.get("algorithm") or "SHA-512",
        "challenge": data.get("challenge"),
        "number": number,
        "salt": data.get("salt"),
        "signature": data.get("signature"),
    }
    altcha = base64.b64encode(
        json.dumps(payload, separators=(",", ":")).encode()
    ).decode()
    opened = HTTP.post(
        url,
        data={"originalRequestToken": token_m.group(1), "altcha": altcha},
        timeout=20,
        headers={
            "User-Agent": _BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml",
            "Referer": url,
        },
        allow_redirects=True,
    )
    return opened.text or ""


def _check_civilservice(url):
    """Search-session links 200 through a bot wall, then an empty closed page."""
    if not _CSJ.search(url or ""):
        return None
    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml",
    }
    try:
        r = HTTP.get(url, timeout=20, allow_redirects=True, headers=headers)
        body = r.text or ""
        if "quick check needed" in body.lower():
            body = _csj_past_wall(url, body) or body
        if "quick check needed" in body.lower():
            return "unverified"
        return classify_response(
            int(r.status_code or 0), body, final_url=str(r.url or url), orig_url=url
        )
    except Exception:
        return "unverified"


def check_job_url(url, timeout=12):
    """Probe one URL. Returns 'dead', 'unverified', or 'ok'."""
    url = (url or "").strip()
    if not url.startswith("http"):
        return "ok"

    for checker in (
        _check_greenhouse,
        _check_lever,
        _check_ashby,
        _check_workday,
        _check_amazon,
        _check_oracle,
        _check_linkedin,
        _check_civilservice,
    ):
        try:
            verdict = checker(url)
        except Exception:
            verdict = None
        if verdict in ("dead", "ok", "unverified"):
            # #region agent log
            host = (urlparse(url).netloc or "").lower()
            if any(
                h in host
                for h in ("amazon.jobs", "mattel.com", "civilservicejobs", "atoz.amazon")
            ):
                _dbg(
                    "B-C-D",
                    "job_validate.py:checker",
                    "specialized checker",
                    {
                        "checker": checker.__name__,
                        "orig": url[:180],
                        "verdict": verdict,
                    },
                )
            # #endregion
            return verdict

    try:
        r = HTTP.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            stream=True,
            headers={
                "User-Agent": _BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            },
        )
        status = int(r.status_code or 0)
        final_url = str(r.url or url)
        chunks, size = [], 0
        try:
            for chunk in r.iter_content(4096):
                if not chunk:
                    continue
                chunks.append(chunk)
                size += len(chunk)
                if size >= 24000:
                    break
        finally:
            r.close()
        body = b"".join(chunks).decode("utf-8", "ignore")
        hist = []
        try:
            hist = [
                {"status": int(h.status_code or 0), "url": str(h.url or "")[:180]}
                for h in (r.history or [])
            ]
        except Exception:
            hist = []
        verdict = classify_response(
            status, body, final_url=final_url, orig_url=url
        )
        # #region agent log
        _dbg(
            "B-C-D",
            "job_validate.py:check_job_url",
            "generic html probe",
            {
                "orig": url[:220],
                "status": status,
                "final": (final_url or "")[:220],
                "same_host": urlparse(url).netloc == urlparse(final_url or "").netloc,
                "hist": hist[:6],
                "title_snip": (body[body.lower().find("<title"): body.lower().find("<title") + 80] if "<title" in body.lower() else "")[:80],
                "bot": bool(_BOT_WALL.search(body)),
                "hard_closed": bool(_HARD_CLOSED.search(body)),
                "closed_html": bool(_CLOSED_HTML.search(body)),
                "looks_open": bool(_LOOKS_OPEN.search(body)),
                "verdict": verdict,
            },
        )
        # #endregion
        return verdict
    except Exception:
        return "unverified"


def _apify_probe_enabled():
    return bool(os.environ.get("APIFY_TOKEN"))


def probe_urls_apify(urls, timeout=300):
    """Browser-render stubborn URLs via Apify. Returns {url: verdict}."""
    urls = [u for u in (urls or []) if u and str(u).startswith("http")]
    if not urls or not _apify_probe_enabled():
        return {}
    actor = os.environ.get("APIFY_JOB_PROBE_ACTOR", APIFY_JOB_PROBE_ACTOR)
    n = min(25, len(urls))
    payload = {
        "startUrls": [{"url": u} for u in urls[:n]],
        "maxCrawlPages": n,
        "maxConcurrency": 3,
        "crawlerType": "playwright:firefox",
        "htmlTransformer": "none",
        "keepUrlFragments": True,
        "maxCrawlDepth": 0,
    }
    try:
        items = run_apify_actor(actor, payload, timeout=timeout) or []
    except Exception as e:
        # Never echo query strings (token) from Apify error URLs.
        msg = str(e).split("?")[0]
        print("jobs apify probe failed (%s)" % msg, file=sys.stderr)
        return {}
    out = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        crawl = it.get("crawl") or {}
        meta = it.get("metadata") or {}
        url = (crawl.get("requestUrl") or it.get("url") or "").strip()
        if not url:
            continue
        status = int(
            crawl.get("httpStatusCode")
            or meta.get("statusCode")
            or it.get("statusCode")
            or 0
        )
        body = it.get("html") or it.get("text") or it.get("markdown") or ""
        final = (it.get("url") or url).strip()
        verdict = classify_response(status, body, final_url=final)
        out[dead_url_key(url)] = verdict
        out[dead_url_key(final)] = verdict
    print(
        "jobs apify probe: %s urls → %s results" % (n, len(items)),
        file=sys.stderr,
    )
    return out


def find_url_verdicts(items, max_workers=6, timeout=12, use_apify=True):
    """Return {job_id: (verdict, url)} for items that need a check."""
    todo = [it for it in (items or []) if needs_url_check(it)]
    linkedin, other = [], []
    for it in todo:
        if _LINKEDIN.search(it.get("url") or ""):
            linkedin.append(it)
        else:
            other.append(it)

    verdicts = {}
    unverified_urls = []

    if other:
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futs = {
                ex.submit(check_job_url, it["url"], timeout): it
                for it in other
            }
            for fut in as_completed(futs):
                it = futs[fut]
                try:
                    verdict = fut.result()
                except Exception:
                    verdict = "unverified"
                verdicts[it["id"]] = (verdict, it.get("url") or "")
                if verdict == "unverified":
                    unverified_urls.append(it.get("url") or "")

    # LinkedIn rate-limits hard — one at a time with a short pause.
    for it in linkedin:
        try:
            verdict = check_job_url(it["url"], timeout=timeout)
        except Exception:
            verdict = "unverified"
        verdicts[it["id"]] = (verdict, it.get("url") or "")
        if verdict == "unverified":
            unverified_urls.append(it.get("url") or "")
        time.sleep(1.0)

    if use_apify and unverified_urls:
        # Dedupe URLs before spending Apify units.
        uniq, seen = [], set()
        for u in unverified_urls:
            key = dead_url_key(u)
            if not key or key in seen:
                continue
            seen.add(key)
            uniq.append(u)
        probed = probe_urls_apify(uniq)
        if probed:
            for jid, (verdict, url) in list(verdicts.items()):
                if verdict != "unverified":
                    continue
                key = dead_url_key(url)
                if key in probed:
                    verdicts[jid] = (probed[key], url)
    return verdicts


def drop_dead_urls(store, dead_ids):
    """Remove dead ids. Returns (store, removed_items)."""
    from kerning_lib.jobs import normalize_jobs

    store = normalize_jobs(store)
    dead = set(dead_ids or [])
    if not dead:
        return store, []
    kept, removed = [], []
    for it in store["items"]:
        if it["id"] in dead:
            removed.append(dict(it))
            continue
        kept.append(it)
    store["items"] = kept
    return store, removed


def apply_verdicts(store, verdicts):
    """Drop dead ids, set status open/unverified, extend denylist.

    Returns (store, removed_items).
    """
    from kerning_lib.jobs import normalize_jobs

    store = normalize_jobs(store)
    dead_ids, dead_urls = [], []
    for jid, (verdict, url) in (verdicts or {}).items():
        if verdict == "dead":
            dead_ids.append(jid)
            if url:
                dead_urls.append(url)
    store, removed = drop_dead_urls(store, dead_ids)
    by_id = {it["id"]: it for it in store["items"]}
    for jid, (verdict, _url) in (verdicts or {}).items():
        if jid not in by_id:
            continue
        if verdict == "unverified":
            by_id[jid]["status"] = "unverified"
        elif verdict == "ok":
            by_id[jid]["status"] = "open"
    store["items"] = list(by_id.values())
    store["dead_urls"] = remember_dead(store.get("dead_urls"), dead_urls)
    return store, removed


def filter_incoming(rows, dead_map):
    """Drop denylisted + freshly dead incoming rows; stamp unverified."""
    out, skipped, unverified = [], 0, 0
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        url = row.get("url") or ""
        if is_denylisted(url, dead_map):
            skipped += 1
            continue
        if needs_url_check(row):
            verdict = check_job_url(url)
            if verdict == "dead":
                skipped += 1
                dead_map = remember_dead(dead_map, [url])
                continue
            if verdict == "unverified":
                row = dict(row)
                row["status"] = "unverified"
                unverified += 1
            else:
                row = dict(row)
                row["status"] = "open"
        else:
            row = dict(row)
            row.setdefault("status", "open")
        out.append(row)
    return out, skipped, unverified, dead_map


def validate_job_urls(store, max_workers=6, use_apify=True):
    """Probe store URLs; drop dead, badge unverified, update denylist.

    Returns (store, removed_items).
    """
    store = dict(store or {})
    items = store.get("items") or []
    candidates = [it for it in items if needs_url_check(it)]
    verdicts = find_url_verdicts(
        candidates, max_workers=max_workers, use_apify=use_apify
    )
    store, removed = apply_verdicts(store, verdicts)
    print(
        "jobs validate: checked %s, dropped %s dead URLs"
        % (len(candidates), len(removed)),
        file=sys.stderr,
    )
    return store, removed
