import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from kerning_lib import analytics_source as src
from kerning_lib.store import DAYS_INDEX_PATH, jobs_stats_path


class AnalyticsSourceTests(unittest.TestCase):
    def test_slim_jobs_day(self):
        slim = src._slim_jobs_day({
            "date": "2026-12-18",
            "open_count": 10,
            "unverified_count": 2,
            "new_today": 3,
            "closed_today": 1,
            "by_source": {"ashby": 4},
            "by_role": {"software": 8},
            "by_seniority": {"mid": 5},
            "by_location_bucket": {"remote": 2},
            "days_open_median": 4.5,
            "days_open_p90": 12,
            "extra": "ignore",
        })
        self.assertEqual(slim["date"], "2026-12-18")
        self.assertEqual(slim["open_count"], 10)
        self.assertEqual(slim["by_source"], {"ashby": 4})
        self.assertNotIn("extra", slim)

    def test_slim_close_day(self):
        slim = src._slim_close_day("2026-12-01", {
            "pool": 40,
            "kept": 4,
            "dropped": {"lexicon": 10, "below_threshold": 20},
            "items": [{"id": "x"}],
            "candidates": [],
            "backfill": True,
        })
        self.assertEqual(slim, {
            "date": "2026-12-01",
            "pool": 40,
            "kept": 4,
            "dropped": {"lexicon": 10, "below_threshold": 20},
            "backfill": True,
        })

    def test_build_payload_from_store(self):
        now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
        files = {
            jobs_stats_path("2026-12-17"): {
                "date": "2026-12-17",
                "open_count": 100,
                "unverified_count": 10,
                "new_today": 5,
                "closed_today": 2,
                "by_source": {},
                "by_role": {},
                "by_seniority": {},
                "by_location_bucket": {},
            },
            jobs_stats_path("2026-12-18"): {
                "date": "2026-12-18",
                "open_count": 110,
                "unverified_count": 12,
                "new_today": 8,
                "closed_today": 1,
                "by_source": {"ashby": 3},
                "by_role": {"software": 90},
                "by_seniority": {"mid": 50},
                "by_location_bucket": {"remote": 20},
            },
            DAYS_INDEX_PATH: {
                "updated_at": "2026-12-18T00:00:00Z",
                "days": {
                    "2026-12-16": {"pool": 50, "kept": 4, "dropped": {"lexicon": 9}},
                    "2026-12-17": {"pool": 60, "kept": 4, "dropped": {"lexicon": 12}},
                },
            },
        }

        def fake_get(pathname):
            return files.get(pathname)

        env = {"KERNING_DATA_DIR": "/tmp/kerning-analytics-test"}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(src, "get_json", side_effect=fake_get), \
                mock.patch.object(src, "_fetch_remote", return_value=None):
            payload = src.build_analytics_payload(days=2, now=now)

        self.assertEqual(payload["prague_date"], "2026-12-18")
        self.assertEqual([d["date"] for d in payload["jobs_days"]], ["2026-12-17", "2026-12-18"])
        self.assertEqual(payload["jobs_days"][1]["open_count"], 110)
        self.assertEqual([d["date"] for d in payload["close_days"]], ["2026-12-16", "2026-12-17"])
        self.assertEqual(payload["close_days"][0]["kept"], 4)

    def test_prefers_remote_without_data_dir(self):
        now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
        remote_jobs = {
            "date": "2026-12-18",
            "open_count": 50,
            "unverified_count": 1,
            "new_today": 2,
            "closed_today": 0,
            "by_source": {},
            "by_role": {},
            "by_seniority": {},
            "by_location_bucket": {},
        }
        remote_index = {
            "days": {"2026-12-18": {"pool": 10, "kept": 4, "dropped": {}}},
        }

        def fake_remote(relpath):
            if relpath.endswith("2026-12-18.stats.json"):
                return remote_jobs
            if relpath == "days/index.json":
                return remote_index
            return None

        env = {k: v for k, v in os.environ.items() if k != "KERNING_DATA_DIR"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(src, "get_json", return_value=None), \
                mock.patch.object(src, "_fetch_remote", side_effect=fake_remote):
            payload = src.build_analytics_payload(days=1, now=now)

        self.assertEqual(payload["jobs_days"][0]["open_count"], 50)
        self.assertEqual(payload["close_days"][0]["pool"], 10)


if __name__ == "__main__":
    unittest.main()
