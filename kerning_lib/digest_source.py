"""The public digest: GitHub Actions commits it to the repo's `data` branch."""

import os

import requests

DIGEST_URL = os.environ.get(
    "KERNING_DIGEST_URL",
    "https://raw.githubusercontent.com/diodames/Kerning/data/digest.json",
)


def fetch_digest(url=DIGEST_URL):
    r = requests.get(url, timeout=10)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, dict) else None
