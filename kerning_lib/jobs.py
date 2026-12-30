"""Design jobs store: LinkedIn (optional Apify) + company ATS boards.

Separate from the article pool. Upserts by id, prunes stale openings, and
dedupes LinkedIn against ATS rows that share company + title.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone

from kerning_lib.http_url import is_http_url
from kerning_lib.store import get_json, put_json

JOBS_PATH = "kerning/jobs.json"
JOBS_PRUNE_DAYS = 14          # drop if not seen in collect for this long
JOBS_MAX_AGE_DAYS = 30        # drop if posted_at older than a month
JOBS_NEW_DAYS = 3             # first_seen within this → "new" in the UI
REGION = "europe"

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_TITLE_NORM = re.compile(r"[^a-z0-9]+")
_DESIGN_TITLE = re.compile(
    r"\b("
    r"product\s+design(?:er|s)?|ux\s+design(?:er|s)?|ui\s+design(?:er|s)?|"
    r"ui/?ux|ux/?ui|brand\s+design(?:er|s)?|graphic\s+design(?:er|s)?|"
    r"design\s+system|visual\s+design(?:er|s)?|interaction\s+design(?:er|s)?|"
    r"web\s*design(?:er|s)?|service\s+design(?:er|s)?|content\s+design(?:er|s)?|"
    r"creative\s+director|creative\s+lead|art\s+director|design\s+manager|"
    r"ux[\s\W]*?(?:market\s+)?research(?:er|s)?|"
    r"user\s+(?:experience\s+)?research(?:er|s)?|"
    r"market\s+research(?:er|s)?[\s\W]*ux|"
    r"produktov[yý]\s+design(?:ér|er)?|grafick[yý]\s+design(?:ér|er)?|"
    r"head\s+of\s+(?:product\s+)?design|director.*design|"
    r"design\s+director|design\s+lead|lead\s+.*design|"
    r"staff\s+.*design|principal\s+.*design"
    r")\b",
    re.I,
)


def empty_jobs():
    return {
        "generated_at": "",
        "region": REGION,
        "items": [],
        "dead_urls": {},
    }


def normalize_jobs(data):
    if not isinstance(data, dict):
        return empty_jobs()
    items = data.get("items")
    if not isinstance(items, list):
        items = []
    out = []
    for raw in items:
        row = normalize_item(raw)
        if row:
            out.append(row)
    dead = data.get("dead_urls")
    if not isinstance(dead, dict):
        dead = {}
    # Keep string→ISO stamp pairs only.
    dead_urls = {
        str(k): str(v)
        for k, v in dead.items()
        if k and isinstance(k, str) and isinstance(v, str)
    }
    return {
        "generated_at": data.get("generated_at") or "",
        "region": data.get("region") or REGION,
        "items": out,
        "dead_urls": dead_urls,
    }


def normalize_item(raw):
    if not isinstance(raw, dict):
        return None
    job_id = str(raw.get("id") or "").strip()
    title = str(raw.get("title") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not job_id or not title or not url or not is_http_url(url):
        return None
    company = str(raw.get("company") or "").strip()
    location = str(raw.get("location") or "").strip()
    source = str(raw.get("source") or "").strip() or "unknown"
    status = str(raw.get("status") or "open").strip().lower()
    if status not in ("open", "unverified"):
        status = "open"
    try:
        posted_at = float(raw.get("posted_at") or 0)
    except (TypeError, ValueError):
        posted_at = 0.0
    return {
        "id": job_id,
        "title": title[:180],
        "company": company[:120],
        "location": location[:160],
        "url": url,
        "source": source,
        "status": status,
        "posted_at": posted_at,
        "first_seen": str(raw.get("first_seen") or ""),
        "last_seen": str(raw.get("last_seen") or ""),
    }


def design_title(title):
    return bool(_DESIGN_TITLE.search(title or ""))


def dedupe_key(company, title):
    c = _TITLE_NORM.sub(" ", (company or "").lower()).strip()
    t = _TITLE_NORM.sub(" ", (title or "").lower()).strip()
    if not c or not t:
        return ""
    return "%s|%s" % (c, t)


def _iso_now(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_ts(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.timestamp()


def posted_within_month(posted_at, now=None, days=JOBS_MAX_AGE_DAYS):
    """True when posted_at is unknown or within the last `days`."""
    try:
        ts = float(posted_at or 0)
    except (TypeError, ValueError):
        ts = 0.0
    if ts <= 0:
        return True
    return ts >= (_now_ts(now) - float(days) * 86400)


def is_new_job(item, now=None, days=JOBS_NEW_DAYS):
    """True when Kerning first saw this role within the last `days`."""
    if not isinstance(item, dict):
        return False
    seen = item.get("first_seen") or ""
    try:
        ts = datetime.strptime(seen, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        ).timestamp()
    except ValueError:
        return False
    return ts >= (_now_ts(now) - float(days) * 86400)


def upsert_jobs(store, incoming, now=None):
    """Merge incoming job items into store. Returns (store, inserted, updated)."""
    store = normalize_jobs(store)
    stamp = _iso_now(now)
    by_id = {it["id"]: dict(it) for it in store["items"]}
    dead_map = store.get("dead_urls") or {}
    inserted = updated = 0
    for raw in incoming or []:
        row = normalize_item(raw)
        if not row:
            continue
        if not posted_within_month(row.get("posted_at"), now=now):
            continue
        # Never re-upsert URLs we already confirmed dead.
        if dead_map:
            from kerning_lib.job_validate import is_denylisted

            if is_denylisted(row.get("url") or "", dead_map):
                continue
        existing = by_id.get(row["id"])
        if existing:
            existing["title"] = row["title"] or existing["title"]
            existing["company"] = row["company"] or existing["company"]
            existing["location"] = row["location"] or existing["location"]
            existing["url"] = row["url"] or existing["url"]
            existing["source"] = row["source"] or existing["source"]
            # Prefer freshly stamped status from validation; keep prior otherwise.
            if raw.get("status") in ("open", "unverified"):
                existing["status"] = raw["status"]
            if row["posted_at"]:
                existing["posted_at"] = row["posted_at"]
            existing["last_seen"] = stamp
            if not existing.get("first_seen"):
                existing["first_seen"] = stamp
            updated += 1
        else:
            row["first_seen"] = stamp
            row["last_seen"] = stamp
            by_id[row["id"]] = row
            inserted += 1
    store["items"] = list(by_id.values())
    store["generated_at"] = stamp
    store["region"] = REGION
    store.setdefault("dead_urls", {})
    return store, inserted, updated


def prune_jobs(
    store,
    now=None,
    days=JOBS_PRUNE_DAYS,
    max_age_days=JOBS_MAX_AGE_DAYS,
):
    """Drop jobs not seen recently, or posted more than a month ago.

    Returns (store, removed) where removed is [(close_reason, item), ...].
    """
    store = normalize_jobs(store)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_ts = now.timestamp()
    seen_cutoff = now_ts - float(days) * 86400
    kept = []
    removed = []
    for it in store["items"]:
        if not posted_within_month(it.get("posted_at"), now=now, days=max_age_days):
            removed.append(("age_prune", dict(it)))
            continue
        seen = it.get("last_seen") or ""
        try:
            ts = datetime.strptime(seen, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            ).timestamp()
        except ValueError:
            ts = it.get("posted_at") or 0
        if ts >= seen_cutoff:
            kept.append(it)
        else:
            removed.append(("stale_prune", dict(it)))
    store["items"] = kept
    return store, removed


def dedupe_linkedin_against_ats(store):
    """When ATS and LinkedIn share company+title, keep the ATS row.

    Returns (store, removed_items).
    """
    store = normalize_jobs(store)
    ats_keys = set()
    for it in store["items"]:
        if it["source"] != "linkedin":
            key = dedupe_key(it["company"], it["title"])
            if key:
                ats_keys.add(key)
    if not ats_keys:
        return store, []
    kept, removed = [], []
    for it in store["items"]:
        if it["source"] == "linkedin":
            key = dedupe_key(it["company"], it["title"])
            if key and key in ats_keys:
                removed.append(dict(it))
                continue
        kept.append(it)
    store["items"] = kept
    return store, removed


def _board_prefix(job_id):
    """greenhouse:figma:123 → greenhouse:figma (social finds boards we don't list)."""
    parts = str(job_id or "").split(":")
    if len(parts) >= 2 and parts[0] in ("greenhouse", "ashby", "lever"):
        return "%s:%s" % (parts[0], parts[1])
    return ""


def drop_absent_ats(store, seen_ids, board_prefixes=None):
    """Remove board rows missing from this collect's ATS fetch.

    Only touches boards we actually queried. Openings discovered via Bluesky/X
    for other companies are left for age / last_seen pruning.

    Returns (store, removed_items).
    """
    store = normalize_jobs(store)
    seen = set(seen_ids or [])
    prefixes = set(board_prefixes or [])
    kept, removed = [], []
    for it in store["items"]:
        if it["source"] not in ("greenhouse", "ashby", "lever"):
            kept.append(it)
            continue
        prefix = _board_prefix(it["id"])
        if prefixes and prefix not in prefixes:
            kept.append(it)
            continue
        if it["id"] not in seen:
            removed.append(dict(it))
            continue
        kept.append(it)
    store["items"] = kept
    return store, removed


def drop_absent_source(store, source, seen_ids):
    """Remove rows for `source` whose ids were not in this collect.

    Returns (store, removed_items).
    """
    store = normalize_jobs(store)
    seen = set(seen_ids or [])
    kept, removed = [], []
    for it in store["items"]:
        if it["source"] != source:
            kept.append(it)
            continue
        if it["id"] not in seen:
            removed.append(dict(it))
            continue
        kept.append(it)
    store["items"] = kept
    return store, removed


def sort_jobs(store, now=None):
    store = normalize_jobs(store)
    now = now or datetime.now(timezone.utc)
    for it in store["items"]:
        it["new"] = is_new_job(it, now=now)
    store["items"].sort(
        key=lambda it: (
            0 if (it.get("status") or "open") != "unverified" else 1,
            0 if it.get("new") else 1,
            -float(it.get("posted_at") or 0),
            it.get("title") or "",
        )
    )
    return store


def run_collect_jobs(no_linkedin=False, no_x=False):
    """Fetch ATS, social job links, optional LinkedIn; upsert, dedupe, prune."""
    from kerning_lib.ats import fetch_ats_jobs, load_companies
    from kerning_lib.social_jobs import fetch_bluesky_jobs, fetch_x_jobs
    from kerning_lib.startupjobs import fetch_startupjobs
    from kerning_lib.newsletter_jobs import fetch_uxjobs, fetch_design_scramble
    from kerning_lib.hardproblems import fetch_hardproblems
    from kerning_lib.cherrydock import fetch_cherrydock
    from kerning_lib.yc_jobs import fetch_yc_designer
    from kerning_lib.startupsgallery import fetch_startupsgallery
    from kerning_lib.board_feeds import fetch_board_feeds
    from kerning_lib.sheet_sources import fetch_sheet_sources
    from kerning_fetch import fetch_linkedin_jobs

    incoming = []
    ats_ids = []
    board_prefixes = set()
    startup_ids = []
    try:
        companies = load_companies()
        board_prefixes = {"%s:%s" % (k, s.lower()) for k, s in companies}
        got = fetch_ats_jobs(companies)
        incoming.extend(got)
        ats_ids = [r["id"] for r in got if r.get("id")]
        print("jobs ats: %s" % len(got), file=sys.stderr)
    except Exception as e:
        print("jobs ats: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_startupjobs()
        incoming.extend(got)
        startup_ids = [r["id"] for r in got if r.get("id")]
    except Exception as e:
        print("startupjobs: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_uxjobs()
        incoming.extend(got)
    except Exception as e:
        print("uxjobs: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_design_scramble(max_posts=None)
        incoming.extend(got)
    except Exception as e:
        print("design scramble: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_hardproblems()
        incoming.extend(got)
    except Exception as e:
        print("hardproblems: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_cherrydock()
        incoming.extend(got)
    except Exception as e:
        print("cherrydock: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_yc_designer()
        incoming.extend(got)
    except Exception as e:
        print("yc jobs: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_startupsgallery()
        incoming.extend(got)
    except Exception as e:
        print("startupsgallery: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_board_feeds()
        incoming.extend(got)
        print("jobs board feeds: %s" % len(got), file=sys.stderr)
    except Exception as e:
        print("board feeds: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_sheet_sources()
        incoming.extend(got)
        print("jobs sheet sources: %s" % len(got), file=sys.stderr)
    except Exception as e:
        print("sheet sources: failed (%s)" % e, file=sys.stderr)

    try:
        got = fetch_bluesky_jobs(days=3)
        incoming.extend(got)
    except Exception as e:
        print("bluesky jobs: failed (%s)" % e, file=sys.stderr)

    if not no_x:
        try:
            got = fetch_x_jobs(days=3)
            incoming.extend(got)
        except Exception as e:
            print("x jobs: failed (%s)" % e, file=sys.stderr)

    if not no_linkedin:
        try:
            got = fetch_linkedin_jobs(1)
            incoming.extend(got)
        except Exception as e:
            print("linkedin jobs: failed (%s)" % e, file=sys.stderr)

    store = normalize_jobs(get_json(JOBS_PATH) or empty_jobs())
    try:
        from kerning_lib.job_validate import filter_incoming

        incoming, skipped, unverified_n, dead_map = filter_incoming(
            incoming, store.get("dead_urls") or {}
        )
        store["dead_urls"] = dead_map
        if skipped:
            print(
                "jobs validate: skipped %s dead incoming URLs" % skipped,
                file=sys.stderr,
            )
        if unverified_n:
            print(
                "jobs validate: %s incoming marked unverified" % unverified_n,
                file=sys.stderr,
            )
    except Exception as e:
        print("jobs validate (incoming): failed (%s)" % e, file=sys.stderr)

    store, inserted, updated = upsert_jobs(store, incoming)
    closures = []
    if ats_ids:
        store, removed = drop_absent_ats(
            store, ats_ids, board_prefixes=board_prefixes or None
        )
        if removed:
            closures.append(("ats_absent", removed))
    if startup_ids:
        store, removed = drop_absent_source(store, "startupjobs", startup_ids)
        if removed:
            closures.append(("startupjobs_absent", removed))
    store, deduped_items = dedupe_linkedin_against_ats(store)
    if deduped_items:
        closures.append(("linkedin_dedupe", deduped_items))
    validated_items = []
    try:
        from kerning_lib.job_validate import validate_job_urls

        store, validated_items = validate_job_urls(store)
        if validated_items:
            closures.append(("validate_dead", validated_items))
    except Exception as e:
        print("jobs validate: failed (%s)" % e, file=sys.stderr)
    store, pruned_pairs = prune_jobs(store)
    # prune_jobs returns (reason, item) pairs — group for the archive helper.
    pruned_by_reason = {}
    for reason, item in pruned_pairs:
        pruned_by_reason.setdefault(reason, []).append(item)
    for reason, items in pruned_by_reason.items():
        closures.append((reason, items))
    store = sort_jobs(store)
    put_json(JOBS_PATH, store)
    try:
        from kerning_lib.jobs_history import archive_collect

        archive_collect(store["items"], closures)
    except Exception as e:
        print("jobs history: failed (%s)" % e, file=sys.stderr)
    # Match prior stderr/API counters: "closed" = board sync + dead URLs only.
    dropped = len(deduped_items)
    pruned = len(pruned_pairs)
    validated = len(validated_items)
    closed = sum(
        len(items)
        for reason, items in closures
        if reason in ("ats_absent", "startupjobs_absent", "validate_dead")
    )
    print(
        "jobs: upserted %s new, %s updated, closed %s, deduped %s, pruned %s, open %s"
        % (inserted, updated, closed, dropped, pruned, len(store["items"])),
        file=sys.stderr,
    )
    return {
        "ok": True,
        "jobs": True,
        "fetched": len(incoming),
        "inserted": inserted,
        "updated": updated,
        "closed": closed,
        "deduped": dropped,
        "pruned": pruned,
        "validated": validated,
        "open": len(store["items"]),
    }
