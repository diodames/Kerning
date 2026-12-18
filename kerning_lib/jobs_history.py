"""Append-only lifecycle ledger + daily rollups for design job listings.

Live `jobs.json` still prunes; this module keeps one record per job id in
monthly partitions on the data branch so future stats can measure duration,
source mix, and demand without full 2h snapshots.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

from kerning_lib.store import get_json, jobs_history_path, jobs_stats_path, put_json
from kerning_lib.windows import prague_date_str, to_prague

CLOSE_VALIDATE_DEAD = "validate_dead"
CLOSE_ATS_ABSENT = "ats_absent"
CLOSE_STARTUPJOBS_ABSENT = "startupjobs_absent"
CLOSE_STALE_PRUNE = "stale_prune"
CLOSE_AGE_PRUNE = "age_prune"
CLOSE_LINKEDIN_DEDUPE = "linkedin_dedupe"

_JOB_COUNTRY_ORDER = [
    "austria", "belgium", "bulgaria", "croatia", "czechia", "denmark",
    "estonia", "finland", "france", "germany", "greece", "hungary",
    "ireland", "italy", "latvia", "lithuania", "luxembourg", "netherlands",
    "norway", "poland", "portugal", "romania", "slovakia", "slovenia",
    "spain", "sweden", "switzerland", "ukraine", "united-kingdom",
]

_JOB_COUNTRY_MARKERS = {
    "austria": [r"\baustria\b", r"\bvienna\b"],
    "belgium": [r"\bbelgium\b", r"\bbrussels\b"],
    "bulgaria": [r"\bbulgaria\b", r"\bsofia\b"],
    "croatia": [r"\bcroatia\b", r"\bzagreb\b"],
    "czechia": [
        r"\bczech\b", r"\bczechia\b", r"\bcesko\b", r"\bcze\b",
        r"\bpraha\b", r"\bprague\b", r"\bpardubice\b",
    ],
    "denmark": [r"\bdenmark\b", r"\bcopenhagen\b"],
    "estonia": [r"\bestonia\b", r"\btallinn\b"],
    "finland": [r"\bfinland\b", r"\bhelsinki\b"],
    "france": [r"\bfrance\b", r"\bparis\b", r"\blyon\b", r"\brumilly\b"],
    "germany": [
        r"\bgermany\b", r"\bdeutschland\b", r"\bberlin\b", r"\bhamburg\b",
        r"\bmunich\b", r"\bmunchen\b", r"\bmagdeburg\b",
    ],
    "greece": [r"\bgreece\b", r"\bathens\b"],
    "hungary": [r"\bhungary\b", r"\bbudapest\b"],
    "ireland": [r"\bireland\b", r"\bdublin\b"],
    "italy": [
        r"\bitaly\b", r"\bitalia\b", r"\brome\b", r"\broma\b",
        r"\bmilan\b", r"\babruzzi\b",
    ],
    "latvia": [r"\blatvia\b", r"\briga\b"],
    "lithuania": [r"\blithuania\b", r"\bvilnius\b"],
    "luxembourg": [r"\bluxembourg\b"],
    "netherlands": [
        r"\bnetherlands\b", r"\bholland\b", r"\bamsterdam\b", r"\bheerenveen\b",
    ],
    "norway": [r"\bnorway\b", r"\boslo\b"],
    "poland": [r"\bpoland\b", r"\bwarsaw\b", r"\bkrakow\b", r"\bcracow\b"],
    "portugal": [
        r"\bportugal\b", r"\blisbon\b", r"\blisboa\b", r"\bporto\b", r"\baveiro\b",
    ],
    "romania": [r"\bromania\b", r"\bbucharest\b"],
    "slovakia": [r"\bslovakia\b", r"\bbratislava\b"],
    "slovenia": [r"\bslovenia\b", r"\bljubljana\b"],
    "spain": [r"\bspain\b", r"\bmadrid\b", r"\bbarcelona\b", r"\basturias\b"],
    "sweden": [r"\bsweden\b", r"\bstockholm\b"],
    "switzerland": [r"\bswitzerland\b", r"\bzurich\b", r"\bgeneva\b"],
    "ukraine": [r"\bukraine\b", r"\bkyiv\b", r"\bkiev\b"],
    "united-kingdom": [
        r"\bunited kingdom\b", r"\bengland\b", r"\bscotland\b", r"\bwales\b",
        r"\buk-based\b", r"\buk\b", r"\blondon\b", r"\bbristol\b", r"\bcardiff\b",
        r"\bbesthorpe\b",
    ],
}

_ROLE_ORDER = ["software", "brand", "research", "content", "other"]


def empty_history():
    return {"generated_at": "", "items": {}}


def _fold(text):
    raw = str(text or "").lower()
    decomposed = unicodedata.normalize("NFD", raw)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def job_role_key(title):
    """Primary role key; mirrors jobs-filter.js jobRoleKeys (first match)."""
    l = _fold(title)
    hit = {}
    if (
        re.search(r"\b(user|ux)[\s\W]*?(?:market\s+)?research", l)
        or re.search(r"\bmarket\s+research(?:er|s)?[\s\W]*ux\b", l)
    ):
        hit["research"] = True
    if (
        re.search(r"\bcontent\s+design", l)
        or re.search(r"\bux\s+writ", l)
        or re.search(r"\bcopywrit", l)
    ):
        hit["content"] = True
    industrial = bool(re.search(r"\bindustrial\b", l) and re.search(r"\bdesign", l))
    product = (not industrial) and bool(
        re.search(r"\bproduct\s+design", l)
        or re.search(r"\bproduktov", l)
        or re.search(r"\bdesign\s+systems?\b", l)
    )
    ux_text = re.sub(r"\bux[\s\W]*?(?:market\s+)?research\w*", " ", l)
    ux_text = re.sub(r"\bmarket\s+research(?:er|s)?[\s\W]*ux\b", " ", ux_text)
    ux_text = re.sub(r"\bux\s+writ\w*", " ", ux_text)
    ux = bool(
        re.search(r"\bux\b", ux_text)
        or re.search(r"\bui\b", ux_text)
        or re.search(r"\buiux\b", ux_text)
        or re.search(r"\binteraction\b", l)
        or re.search(r"\bconversational\b", l)
    )
    if product or ux:
        hit["software"] = True
    if (
        re.search(r"\bbrand\b", l)
        or re.search(r"\bgraphic\b", l)
        or re.search(r"\bvisual\b", l)
        or (re.search(r"\bdigital\b", l) and re.search(r"\bdesign", l))
        or re.search(r"\bweb\s*design", l)
        or re.search(r"\bart\s+director", l)
    ):
        hit["brand"] = True
    keys = [k for k in _ROLE_ORDER if k != "other" and hit.get(k)]
    if not keys:
        keys = ["other"]
    return keys[0]


def job_seniority_key(title):
    """One seniority bucket; mirrors jobs-filter.js jobSeniorityKey."""
    l = _fold(title)
    if (
        re.search(r"\bdirector\b", l)
        or re.search(r"\bhead of\b", l)
        or re.search(r"\bvp\b", l)
        or re.search(r"\bvice president\b", l)
        or re.search(r"\bchief\b", l)
    ):
        return "director"
    if (
        re.search(r"\bstaff\b", l)
        or re.search(r"\bprincipal\b", l)
        or re.search(r"\blead\b", l)
        or re.search(r"\bexpert\b", l)
        or re.search(r"\bmanager\b", l)
    ):
        return "staff"
    if re.search(r"\bsenior\b", l) or re.search(r"\bsr\b", l):
        return "senior"
    if (
        re.search(r"\bjunior\b", l)
        or re.search(r"\bintern(?:ship)?\b", l)
        or re.search(r"\btrainee\b", l)
        or re.search(r"\bstudents?\b", l)
        or re.search(r"\bworking student\b", l)
        or re.search(r"\bassistant\b", l)
    ):
        return "junior"
    return "mid"


def job_location_bucket(location):
    """Primary location key; prefer a country over bare remote/europe."""
    l = _fold(location)
    if not l:
        return "unknown"
    keys = []
    if re.search(r"\bremote\b", l):
        keys.append("remote")
    for key in _JOB_COUNTRY_ORDER:
        for pattern in _JOB_COUNTRY_MARKERS.get(key) or []:
            if re.search(pattern, l):
                keys.append(key)
                break
    if "europe" not in keys and all(k == "remote" for k in keys) and re.search(
        r"\b(europe|emea)\b", l
    ):
        keys.append("europe")
    if not keys:
        return "unknown"
    countries = [k for k in keys if k not in ("remote", "europe")]
    if countries:
        return countries[0]
    if "europe" in keys:
        return "europe"
    return keys[0]


def _iso_now(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _month_from_iso(iso, fallback_now=None):
    text = str(iso or "").strip()
    if len(text) >= 7 and text[4] == "-":
        return text[:7]
    stamp = _iso_now(fallback_now)
    return stamp[:7]


def _parse_iso(iso):
    text = str(iso or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def normalize_history(data):
    if not isinstance(data, dict):
        return empty_history()
    items = data.get("items")
    if not isinstance(items, dict):
        items = {}
    out = {}
    for key, raw in items.items():
        row = normalize_history_item(raw)
        if row:
            out[row["id"]] = row
    return {
        "generated_at": str(data.get("generated_at") or ""),
        "items": out,
    }


def normalize_history_item(raw):
    if not isinstance(raw, dict):
        return None
    job_id = str(raw.get("id") or "").strip()
    title = str(raw.get("title") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not job_id or not title or not url:
        return None
    status = str(raw.get("last_status") or "open").strip().lower()
    if status not in ("open", "unverified"):
        status = "open"
    try:
        posted_at = float(raw.get("posted_at") or 0)
    except (TypeError, ValueError):
        posted_at = 0.0
    closed_at = raw.get("closed_at")
    if closed_at is not None:
        closed_at = str(closed_at).strip() or None
    close_reason = raw.get("close_reason")
    if close_reason is not None:
        close_reason = str(close_reason).strip() or None
    reopened_at = raw.get("reopened_at")
    if reopened_at is not None:
        reopened_at = str(reopened_at).strip() or None
    role = str(raw.get("role") or "").strip() or job_role_key(title)
    seniority = str(raw.get("seniority") or "").strip() or job_seniority_key(title)
    location = str(raw.get("location") or "").strip()
    location_bucket = (
        str(raw.get("location_bucket") or "").strip()
        or job_location_bucket(location)
    )
    return {
        "id": job_id,
        "title": title[:180],
        "company": str(raw.get("company") or "").strip()[:120],
        "location": location[:160],
        "url": url,
        "source": str(raw.get("source") or "").strip() or "unknown",
        "posted_at": posted_at,
        "first_seen": str(raw.get("first_seen") or ""),
        "last_seen": str(raw.get("last_seen") or ""),
        "last_status": status,
        "closed_at": closed_at,
        "close_reason": close_reason,
        "reopened_at": reopened_at,
        "role": role,
        "seniority": seniority,
        "location_bucket": location_bucket,
    }


def history_record_from_job(item, now=None):
    """Build a ledger row from a live jobs.json item."""
    if not isinstance(item, dict):
        return None
    title = str(item.get("title") or "").strip()
    job_id = str(item.get("id") or "").strip()
    url = str(item.get("url") or "").strip()
    if not job_id or not title or not url:
        return None
    stamp = _iso_now(now)
    status = str(item.get("status") or "open").strip().lower()
    if status not in ("open", "unverified"):
        status = "open"
    try:
        posted_at = float(item.get("posted_at") or 0)
    except (TypeError, ValueError):
        posted_at = 0.0
    first_seen = str(item.get("first_seen") or "") or stamp
    last_seen = str(item.get("last_seen") or "") or stamp
    location = str(item.get("location") or "").strip()
    return {
        "id": job_id,
        "title": title[:180],
        "company": str(item.get("company") or "").strip()[:120],
        "location": location[:160],
        "url": url,
        "source": str(item.get("source") or "").strip() or "unknown",
        "posted_at": posted_at,
        "first_seen": first_seen,
        "last_seen": last_seen,
        "last_status": status,
        "closed_at": None,
        "close_reason": None,
        "reopened_at": None,
        "role": job_role_key(title),
        "seniority": job_seniority_key(title),
        "location_bucket": job_location_bucket(location),
    }


def _bump_count(bucket, key):
    key = key or "unknown"
    bucket[key] = int(bucket.get(key) or 0) + 1


def _percentile(sorted_vals, p):
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    rank = (len(sorted_vals) - 1) * (float(p) / 100.0)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = rank - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _days_open(record):
    first = _parse_iso(record.get("first_seen"))
    closed = _parse_iso(record.get("closed_at"))
    if not first or not closed:
        return None
    return max(0.0, (closed - first).total_seconds() / 86400.0)


def build_daily_stats(open_items, closed_records, date_str, now=None):
    """Chart-ready aggregates for one Prague calendar day."""
    open_items = list(open_items or [])
    closed_records = list(closed_records or [])
    date_str = str(date_str or prague_date_str(now))
    by_source = {}
    by_role = {}
    by_seniority = {}
    by_location = {}
    open_count = 0
    unverified_count = 0
    new_today = 0
    for it in open_items:
        open_count += 1
        if str(it.get("status") or "open") == "unverified":
            unverified_count += 1
        first = str(it.get("first_seen") or "")
        if first and prague_date_str(first) == date_str:
            new_today += 1
        title = it.get("title") or ""
        location = it.get("location") or ""
        role = job_role_key(title)
        seniority = job_seniority_key(title)
        loc = job_location_bucket(location)
        _bump_count(by_source, it.get("source"))
        _bump_count(by_role, role)
        _bump_count(by_seniority, seniority)
        _bump_count(by_location, loc)

    closed_today = []
    for rec in closed_records:
        closed_at = str(rec.get("closed_at") or "")
        if closed_at and prague_date_str(closed_at) == date_str:
            closed_today.append(rec)

    durations = []
    for rec in closed_today:
        days = _days_open(rec)
        if days is not None:
            durations.append(days)
    durations.sort()

    return {
        "date": date_str,
        "generated_at": _iso_now(now),
        "open_count": open_count,
        "unverified_count": unverified_count,
        "new_today": new_today,
        "closed_today": len(closed_today),
        "by_source": by_source,
        "by_role": by_role,
        "by_seniority": by_seniority,
        "by_location_bucket": by_location,
        "days_open_median": _percentile(durations, 50),
        "days_open_p90": _percentile(durations, 90),
    }


class JobsHistoryWriter:
    """Load/merge monthly ledger files and flush once per collect."""

    def __init__(self, now=None):
        self.now = now or datetime.now(timezone.utc)
        if self.now.tzinfo is None:
            self.now = self.now.replace(tzinfo=timezone.utc)
        self._months = {}
        self.closed_this_run = []

    def _load_month(self, yyyy_mm):
        if yyyy_mm not in self._months:
            raw = get_json(jobs_history_path(yyyy_mm))
            self._months[yyyy_mm] = normalize_history(raw or empty_history())
        return self._months[yyyy_mm]

    def _find_record(self, job_id, first_seen=""):
        """Return (yyyy_mm, record) if present in a loaded or birth month file."""
        candidates = []
        birth = _month_from_iso(first_seen, self.now)
        candidates.append(birth)
        current = _iso_now(self.now)[:7]
        if current not in candidates:
            candidates.append(current)
        for mm in list(self._months.keys()):
            if mm not in candidates:
                candidates.append(mm)
        for mm in candidates:
            hist = self._load_month(mm)
            rec = hist["items"].get(job_id)
            if rec:
                return mm, rec
        return birth, None

    def upsert_open(self, items):
        """Upsert currently-open live items into their birth-month ledger."""
        stamp = _iso_now(self.now)
        for raw in items or []:
            incoming = history_record_from_job(raw, now=self.now)
            if not incoming:
                continue
            mm, existing = self._find_record(incoming["id"], incoming["first_seen"])
            hist = self._load_month(mm)
            if existing:
                if existing.get("closed_at"):
                    existing["reopened_at"] = stamp
                    existing["closed_at"] = None
                    existing["close_reason"] = None
                existing["title"] = incoming["title"] or existing["title"]
                existing["company"] = incoming["company"] or existing["company"]
                existing["location"] = incoming["location"] or existing["location"]
                existing["url"] = incoming["url"] or existing["url"]
                existing["source"] = incoming["source"] or existing["source"]
                existing["last_status"] = incoming["last_status"]
                existing["last_seen"] = incoming["last_seen"] or stamp
                if incoming["posted_at"]:
                    existing["posted_at"] = incoming["posted_at"]
                # Facets follow the latest title/location while open.
                existing["role"] = job_role_key(existing["title"])
                existing["seniority"] = job_seniority_key(existing["title"])
                existing["location_bucket"] = job_location_bucket(
                    existing["location"]
                )
                if not existing.get("first_seen"):
                    existing["first_seen"] = incoming["first_seen"]
                hist["items"][existing["id"]] = existing
            else:
                # Prefer immutable first_seen from live store.
                hist["items"][incoming["id"]] = incoming
            hist["generated_at"] = stamp

    def close_items(self, items, reason, closed_at=None):
        """Mark removed live items closed with a durable reason."""
        stamp = closed_at or _iso_now(self.now)
        reason = str(reason or "").strip() or "unknown"
        for raw in items or []:
            if not isinstance(raw, dict):
                continue
            job_id = str(raw.get("id") or "").strip()
            if not job_id:
                continue
            first_seen = str(raw.get("first_seen") or "")
            mm, existing = self._find_record(job_id, first_seen)
            hist = self._load_month(mm)
            if existing and existing.get("closed_at") and existing.get("close_reason"):
                # Already closed; keep the first close (no double-count in rollup).
                continue
            if existing:
                existing["title"] = str(raw.get("title") or existing["title"])
                existing["company"] = str(
                    raw.get("company") or existing["company"]
                )
                existing["location"] = str(
                    raw.get("location") or existing["location"]
                )
                existing["url"] = str(raw.get("url") or existing["url"])
                existing["source"] = str(
                    raw.get("source") or existing["source"]
                )
                if raw.get("last_seen"):
                    existing["last_seen"] = str(raw["last_seen"])
                existing["closed_at"] = stamp
                existing["close_reason"] = reason
                existing["last_status"] = str(
                    raw.get("status") or existing.get("last_status") or "open"
                )
                existing["role"] = job_role_key(existing["title"])
                existing["seniority"] = job_seniority_key(existing["title"])
                existing["location_bucket"] = job_location_bucket(
                    existing["location"]
                )
                rec = existing
            else:
                rec = history_record_from_job(raw, now=self.now)
                if not rec:
                    continue
                rec["closed_at"] = stamp
                rec["close_reason"] = reason
            hist["items"][job_id] = rec
            hist["generated_at"] = stamp
            self.closed_this_run.append(dict(rec))

    def flush(self):
        """Write dirty month files."""
        stamp = _iso_now(self.now)
        written = []
        for mm, hist in self._months.items():
            hist = normalize_history(hist)
            hist["generated_at"] = stamp
            put_json(jobs_history_path(mm), hist)
            written.append(mm)
        return written


def write_daily_jobs_stats(open_items, closed_records, now=None):
    """Overwrite today's Prague-day rollup on the data branch."""
    now = now or datetime.now(timezone.utc)
    date_str = prague_date_str(to_prague(now))
    stats = build_daily_stats(open_items, closed_records, date_str, now=now)
    put_json(jobs_stats_path(date_str), stats)
    return stats


def archive_collect(open_items, closures, now=None):
    """Upsert open set, apply closures [(reason, items), ...], write stats.

    Returns (months_written, daily_stats).
    """
    writer = JobsHistoryWriter(now=now)
    writer.upsert_open(open_items)
    for reason, items in closures or []:
        writer.close_items(items, reason)
    months = writer.flush()
    # After flush, open items should be the final live store (already open).
    # Closures in this run feed closed_today; also re-read is unnecessary.
    stats = write_daily_jobs_stats(
        open_items, writer.closed_this_run, now=now
    )
    return months, stats


def seed_history_from_jobs(store, now=None):
    """One-shot: seed ledger from current live jobs.json as all-open."""
    items = []
    if isinstance(store, dict):
        items = store.get("items") or []
    writer = JobsHistoryWriter(now=now)
    writer.upsert_open(items)
    months = writer.flush()
    stats = write_daily_jobs_stats(items, [], now=now)
    return {
        "months": months,
        "seeded": len(items),
        "stats": stats,
    }
