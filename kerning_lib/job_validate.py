"""Probe job apply URLs and drop listings that are clearly gone.

Used for newsletter / portal rows (Design Scramble, UX Jobs Weekly, …) where
we don't get a live board feed. Greenhouse / Ashby / Lever / StartupJobs are
handled by drop_absent_* instead.

Conservative: 404/410 (and clear “closed” HTML) → dead. 403/401/429/5xx and
network errors → keep (bot walls and flaky hosts).
"""

from __future__ import annotations

import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from kerning_fetch import HTTP, UA

_SKIP_SOURCES = frozenset({"greenhouse", "ashby", "lever", "startupjobs"})
_DEAD_STATUS = frozenset({404, 410, 451})
_KEEP_STATUS = frozenset({401, 403, 429})
_CLOSED_HTML = re.compile(
    r"("
    r"no longer (?:available|accepting)|"
    r"job (?:is )?(?:closed|expired|not found)|"
    r"position (?:has been )?filled|"
    r"this (?:job|role|posting|position) (?:is )?(?:closed|no longer)|"
    r"page not found|"
    r"we couldn.?t find (?:this|that) (?:job|page)|"
    r"sorry,? this job"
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


def needs_url_check(item):
    if not isinstance(item, dict):
        return False
    if (item.get("source") or "") in _SKIP_SOURCES:
        return False
    url = (item.get("url") or "").strip()
    return url.startswith("http")


def classify_response(status, body=""):
    """Return 'dead' or 'ok' (keep)."""
    if status in _DEAD_STATUS:
        return "dead"
    if status in _KEEP_STATUS or status >= 500 or status == 0:
        return "ok"
    if status == 200 and body:
        if _CLOSED_HTML.search(body) and not _LOOKS_OPEN.search(body):
            return "dead"
    if 200 <= status < 400:
        return "ok"
    # Odd 4xx (other than keep/dead sets) — keep to avoid false drops.
    return "ok"


def check_job_url(url, timeout=12):
    """Probe one URL. Returns 'dead' or 'ok'."""
    try:
        r = HTTP.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            stream=True,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            },
        )
        status = int(r.status_code or 0)
        chunks, size = [], 0
        try:
            for chunk in r.iter_content(4096):
                if not chunk:
                    continue
                chunks.append(chunk)
                size += len(chunk)
                if size >= 16000:
                    break
        finally:
            r.close()
        body = b"".join(chunks).decode("utf-8", "ignore")
        return classify_response(status, body)
    except Exception:
        return "ok"


def find_dead_job_ids(items, max_workers=6, timeout=12):
    """Return ids whose apply URLs look gone."""
    todo = [it for it in (items or []) if needs_url_check(it)]
    if not todo:
        return []
    dead = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {
            ex.submit(check_job_url, it["url"], timeout): it
            for it in todo
        }
        for fut in as_completed(futs):
            it = futs[fut]
            try:
                verdict = fut.result()
            except Exception:
                verdict = "ok"
            if verdict == "dead":
                dead.append(it["id"])
    return dead


def drop_dead_urls(store, dead_ids):
    """Remove jobs whose ids are in dead_ids. Returns (store, dropped)."""
    from kerning_lib.jobs import normalize_jobs

    store = normalize_jobs(store)
    dead = set(dead_ids or [])
    if not dead:
        return store, 0
    kept, n = [], 0
    for it in store["items"]:
        if it["id"] in dead:
            n += 1
            continue
        kept.append(it)
    store["items"] = kept
    return store, n


def validate_job_urls(store, max_workers=6):
    """Probe external job URLs; drop clear 404/closed pages."""
    candidates = [it for it in (store.get("items") or []) if needs_url_check(it)]
    dead = find_dead_job_ids(candidates, max_workers=max_workers)
    store, n = drop_dead_urls(store, dead)
    print(
        "jobs validate: checked %s, dropped %s dead URLs" % (len(candidates), n),
        file=sys.stderr,
    )
    return store, n
