"""The public digest and jobs pack: GitHub Actions commits them to `data`."""

import os

import requests

DIGEST_URL = os.environ.get(
    "KERNING_DIGEST_URL",
    "https://raw.githubusercontent.com/diodames/Kerning/data/digest.json",
)
JOBS_URL = os.environ.get(
    "KERNING_JOBS_URL",
    "https://raw.githubusercontent.com/diodames/Kerning/data/jobs.json",
)


def _fetch_json(url):
    r = requests.get(url, timeout=10)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, dict) else None


def fetch_digest(url=DIGEST_URL):
    return _fetch_json(url)


def fetch_jobs(url=JOBS_URL):
    return _fetch_json(url)
