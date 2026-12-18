#!/usr/bin/env python3
"""One-shot: seed jobs/history from the current live jobs.json as all-open.

Usage:
  KERNING_DATA_DIR=data python scripts/seed_jobs_history.py
  # or with the data-branch worktree used by Actions:
  KERNING_DATA_DIR=/path/to/data-worktree python scripts/seed_jobs_history.py

Does not reconstruct closed listings from git history.
"""

from __future__ import annotations

import json
import sys

from kerning_lib.jobs import JOBS_PATH, empty_jobs, normalize_jobs
from kerning_lib.jobs_history import seed_history_from_jobs
from kerning_lib.store import get_json


def main(argv=None):
    argv = list(argv or sys.argv[1:])
    store = normalize_jobs(get_json(JOBS_PATH) or empty_jobs())
    if not store["items"]:
        print("no jobs in %s — nothing to seed" % JOBS_PATH, file=sys.stderr)
        return 1
    result = seed_history_from_jobs(store)
    print(
        json.dumps(
            {
                "ok": True,
                "seeded": result["seeded"],
                "months": result["months"],
                "open_count": result["stats"].get("open_count"),
                "date": result["stats"].get("date"),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
