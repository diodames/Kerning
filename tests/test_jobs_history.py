"""Jobs lifecycle ledger + daily rollups."""

import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from kerning_lib import jobs_history as jh
from kerning_lib.store import get_json, jobs_history_path, jobs_stats_path


class FacetTests(unittest.TestCase):
    def test_role_and_seniority(self):
        self.assertEqual(jh.job_role_key("Senior Product Designer"), "software")
        self.assertEqual(jh.job_seniority_key("Senior Product Designer"), "senior")
        self.assertEqual(jh.job_role_key("Brand Designer"), "brand")
        self.assertEqual(jh.job_role_key("UX Researcher"), "research")
        self.assertEqual(jh.job_role_key("Content Designer"), "content")
        self.assertEqual(jh.job_seniority_key("Head of Design"), "director")
        self.assertEqual(jh.job_seniority_key("Staff Designer"), "staff")
        self.assertEqual(jh.job_seniority_key("Junior Designer"), "junior")

    def test_location_bucket_prefers_country(self):
        self.assertEqual(
            jh.job_location_bucket("Remote, Berlin, Germany"), "germany"
        )
        self.assertEqual(jh.job_location_bucket("Remote Europe"), "europe")
        self.assertEqual(jh.job_location_bucket("Remote"), "remote")
        self.assertEqual(jh.job_location_bucket(""), "unknown")


class HistoryMergeTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.env = mock.patch.dict(
            os.environ, {"KERNING_DATA_DIR": self._tmpdir.name}
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def _job(self, job_id="greenhouse:acme:1", **extra):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        base = {
            "id": job_id,
            "title": "Senior Product Designer",
            "company": "Acme",
            "location": "Berlin, Germany",
            "url": "https://boards.greenhouse.io/acme/jobs/1",
            "source": "greenhouse",
            "status": "open",
            "posted_at": now.timestamp(),
            "first_seen": "2026-12-01T08:00:00Z",
            "last_seen": "2026-12-13T12:00:00Z",
        }
        base.update(extra)
        return base

    def test_upsert_open_and_close_preserves_first_seen(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        job = self._job()
        months, stats = jh.archive_collect([job], [], now=now)
        self.assertEqual(months, ["2026-12"])
        hist = get_json(jobs_history_path("2026-12"))
        rec = hist["items"]["greenhouse:acme:1"]
        self.assertEqual(rec["first_seen"], "2026-12-01T08:00:00Z")
        self.assertIsNone(rec["closed_at"])
        self.assertEqual(rec["role"], "software")
        self.assertEqual(rec["seniority"], "senior")
        self.assertEqual(rec["location_bucket"], "germany")
        self.assertEqual(stats["open_count"], 1)
        self.assertEqual(stats["new_today"], 0)

        closed_job = dict(job)
        months, stats = jh.archive_collect(
            [],
            [("ats_absent", [closed_job])],
            now=now,
        )
        hist = get_json(jobs_history_path("2026-12"))
        rec = hist["items"]["greenhouse:acme:1"]
        self.assertEqual(rec["first_seen"], "2026-12-01T08:00:00Z")
        self.assertEqual(rec["closed_at"], "2026-12-13T12:00:00Z")
        self.assertEqual(rec["close_reason"], "ats_absent")
        self.assertEqual(stats["open_count"], 0)
        self.assertEqual(stats["closed_today"], 1)
        self.assertIsNotNone(stats["days_open_median"])

    def test_reopen_clears_close(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        job = self._job()
        jh.archive_collect([], [("validate_dead", [job])], now=now)
        later = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        reopened = dict(job)
        reopened["last_seen"] = "2026-12-14T10:00:00Z"
        reopened["status"] = "open"
        jh.archive_collect([reopened], [], now=later)
        hist = get_json(jobs_history_path("2026-12"))
        rec = hist["items"]["greenhouse:acme:1"]
        self.assertIsNone(rec["closed_at"])
        self.assertIsNone(rec["close_reason"])
        self.assertEqual(rec["reopened_at"], "2026-12-14T10:00:00Z")
        self.assertEqual(rec["last_seen"], "2026-12-14T10:00:00Z")

    def test_close_reasons_round_trip(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        reasons = [
            jh.CLOSE_VALIDATE_DEAD,
            jh.CLOSE_ATS_ABSENT,
            jh.CLOSE_STARTUPJOBS_ABSENT,
            jh.CLOSE_STALE_PRUNE,
            jh.CLOSE_AGE_PRUNE,
            jh.CLOSE_LINKEDIN_DEDUPE,
        ]
        for i, reason in enumerate(reasons):
            job = self._job(
                job_id="greenhouse:acme:%s" % i,
                first_seen="2026-12-01T08:00:00Z",
            )
            jh.archive_collect([job], [], now=now)
            jh.archive_collect([], [(reason, [job])], now=now)
            hist = get_json(jobs_history_path("2026-12"))
            self.assertEqual(
                hist["items"]["greenhouse:acme:%s" % i]["close_reason"], reason
            )

    def test_daily_stats_breakdowns_and_new_today(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        open_items = [
            self._job(
                job_id="a",
                title="Junior UX Designer",
                location="Remote",
                source="linkedin",
                first_seen="2026-12-13T08:00:00Z",
                status="unverified",
            ),
            self._job(
                job_id="b",
                title="Brand Designer",
                location="Paris, France",
                source="greenhouse",
                first_seen="2026-12-01T08:00:00Z",
            ),
        ]
        closed = [
            jh.history_record_from_job(
                self._job(
                    job_id="c",
                    first_seen="2026-12-10T08:00:00Z",
                    last_seen="2026-12-13T10:00:00Z",
                ),
                now=now,
            )
        ]
        closed[0]["closed_at"] = "2026-12-13T11:00:00Z"
        closed[0]["close_reason"] = "age_prune"
        stats = jh.build_daily_stats(
            open_items, closed, "2026-12-13", now=now
        )
        self.assertEqual(stats["open_count"], 2)
        self.assertEqual(stats["unverified_count"], 1)
        self.assertEqual(stats["new_today"], 1)
        self.assertEqual(stats["closed_today"], 1)
        self.assertEqual(stats["by_source"]["linkedin"], 1)
        self.assertEqual(stats["by_source"]["greenhouse"], 1)
        self.assertEqual(stats["by_role"]["software"], 1)
        self.assertEqual(stats["by_role"]["brand"], 1)
        self.assertEqual(stats["by_seniority"]["junior"], 1)
        self.assertEqual(stats["by_location_bucket"]["remote"], 1)
        self.assertEqual(stats["by_location_bucket"]["france"], 1)

    def test_seed_history_from_jobs(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        store = {"items": [self._job(), self._job(job_id="greenhouse:acme:2")]}
        result = jh.seed_history_from_jobs(store, now=now)
        self.assertEqual(result["seeded"], 2)
        hist = get_json(jobs_history_path("2026-12"))
        self.assertEqual(len(hist["items"]), 2)
        stats = get_json(jobs_stats_path("2026-12-13"))
        self.assertEqual(stats["open_count"], 2)


if __name__ == "__main__":
    unittest.main()
