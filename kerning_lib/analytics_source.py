"""Historical analytics packs from the `data` branch (or local KERNING_DATA_DIR).

Jobs daily rollups: jobs/days/YYYY-MM-DD.stats.json
Article close summary: days/index.json (pool / kept / dropped, no story bodies)
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import requests

from kerning_lib.store import DAYS_INDEX_PATH, get_json, jobs_stats_path
from kerning_lib.windows import prague_date_str, to_prague

DATA_BASE = os.environ.get(
    "KERNING_DATA_BASE",
    "https://raw.githubusercontent.com/diodames/Kerning/data",
).rstrip("/")

DEFAULT_JOBS_DAYS = 30
MAX_JOBS_DAYS = 90


def _fetch_remote(relpath):
    url = "%s/%s" % (DATA_BASE, relpath.lstrip("/"))
    r = requests.get(url, timeout=12)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, dict) else None


def _load_json(store_key, remote_relpath):
    """Load one JSON pack for analytics.

    With ``KERNING_DATA_DIR`` (Actions / local worktree), read the store first.
    Otherwise prefer the public ``data`` branch (same source as ``/api/jobs``),
    then fall back to blob or the repo ``data/`` checkout.
    """
    if os.environ.get("KERNING_DATA_DIR"):
        data = get_json(store_key)
        if isinstance(data, dict):
            return data
    try:
        remote = _fetch_remote(remote_relpath)
        if isinstance(remote, dict):
            return remote
    except Exception:
        pass
    data = get_json(store_key)
    return data if isinstance(data, dict) else None


def _date_range_ending(end_date, days):
    days = max(1, int(days))
    out = []
    for i in range(days - 1, -1, -1):
        out.append((end_date - timedelta(days=i)).isoformat())
    return out


def _slim_jobs_day(stats):
    if not isinstance(stats, dict):
        return None
    date_str = str(stats.get("date") or "")
    if not date_str:
        return None
    return {
        "date": date_str,
        "open_count": int(stats.get("open_count") or 0),
        "unverified_count": int(stats.get("unverified_count") or 0),
        "new_today": int(stats.get("new_today") or 0),
        "closed_today": int(stats.get("closed_today") or 0),
        "by_source": dict(stats.get("by_source") or {}),
        "by_role": dict(stats.get("by_role") or {}),
        "by_seniority": dict(stats.get("by_seniority") or {}),
        "by_location_bucket": dict(stats.get("by_location_bucket") or {}),
        "days_open_median": stats.get("days_open_median"),
        "days_open_p90": stats.get("days_open_p90"),
    }


def _slim_close_day(date_str, entry):
    if not isinstance(entry, dict):
        return None
    dropped = entry.get("dropped") or {}
    if not isinstance(dropped, dict):
        dropped = {}
    return {
        "date": date_str,
        "pool": int(entry.get("pool") or 0),
        "kept": int(entry.get("kept") or 0),
        "dropped": {str(k): int(v or 0) for k, v in dropped.items()},
        "backfill": bool(entry.get("backfill")),
    }


def load_jobs_day_stats(days=DEFAULT_JOBS_DAYS, now=None):
    """Return chronological list of slim daily jobs stats (missing days omitted)."""
    days = min(MAX_JOBS_DAYS, max(1, int(days or DEFAULT_JOBS_DAYS)))
    now = now or datetime.now(timezone.utc)
    end = to_prague(now).date()
    out = []
    for date_str in _date_range_ending(end, days):
        stats = _load_json(jobs_stats_path(date_str), "jobs/days/%s.stats.json" % date_str)
        slim = _slim_jobs_day(stats)
        if slim:
            out.append(slim)
    return out


def load_close_day_series(now=None):
    """Return chronological close-day summaries from days/index.json."""
    index = _load_json(DAYS_INDEX_PATH, "days/index.json") or {}
    raw = index.get("days") if isinstance(index, dict) else None
    if not isinstance(raw, dict):
        return []
    out = []
    for date_str in sorted(raw.keys()):
        slim = _slim_close_day(date_str, raw[date_str])
        if slim:
            out.append(slim)
    return out


def build_analytics_payload(days=DEFAULT_JOBS_DAYS, now=None):
    now = now or datetime.now(timezone.utc)
    jobs_days = load_jobs_day_stats(days=days, now=now)
    close_days = load_close_day_series(now=now)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "prague_date": prague_date_str(now),
        "jobs_days": jobs_days,
        "close_days": close_days,
    }
