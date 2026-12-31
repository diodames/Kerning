"""GET /api/read?id=<12 hex> — how the reader should show one digest story.

Takes a story id, never a URL, so it only ever fetches pages already in the
digest. See kerning_lib/reader.py for the reader, frame, and link rules.
"""

from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse
import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from kerning_lib import tldr  # noqa: E402
from kerning_lib.digest_source import fetch_digest  # noqa: E402
from kerning_lib.http import log_internal, parse_read_query, public_error  # noqa: E402
from kerning_lib.reader import ID_RE, find_item, read_item  # noqa: E402

DIGEST_TTL = 600
MISS_REFRESH = 60
READ_CACHE = "public, max-age=300, s-maxage=86400, stale-while-revalidate=604800"
RETRY_CACHE = "public, max-age=60, s-maxage=3600"
MISSING_CACHE = "public, max-age=30, s-maxage=60"

_memo = {"at": 0.0, "data": None}


def cached_digest(refresh=False, now=None):
    now = time.time() if now is None else now
    if refresh or _memo["data"] is None or now - _memo["at"] > DIGEST_TTL:
        _memo["data"] = fetch_digest()
        _memo["at"] = now
    return _memo["data"]


def lookup(item_id, now=None):
    """The story in the digest, refetching once if a new close may have added it."""
    now = time.time() if now is None else now
    item = find_item(cached_digest(now=now), item_id)
    if item is None and now - _memo["at"] > MISS_REFRESH:
        item = find_item(cached_digest(refresh=True, now=now), item_id)
    return item


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = parse_read_query(urlparse(self.path or "").query)
        if parsed is None:
            _send(self, 400, {"error": "bad-query"}, "no-store")
            return
        item_id = parsed["id"]
        if not ID_RE.match(item_id):
            _send(self, 400, {"error": "bad-id"}, "no-store")
            return
        try:
            item = lookup(item_id)
        except Exception as e:
            log_internal("api/read", e)
            _send(self, 502, public_error(), "no-store")
            return
        if item is None:
            _send(self, 404, {"error": "not-in-digest"}, MISSING_CACHE)
            return
        payload = read_item(item)
        _send(self, 200, payload, cache_for(payload))

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def cache_for(payload):
    """Fetch failures, and articles missing a TL;DR the key could add, are retried soon."""
    if payload.get("reason") == "fetch_failed":
        return RETRY_CACHE
    article = payload.get("article") or {}
    if payload.get("view") == "reader" and tldr.enabled() and not article.get("tldr"):
        return RETRY_CACHE
    return READ_CACHE


def _send(http, status, payload, cache):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    http.send_response(status)
    http.send_header("Content-Type", "application/json; charset=utf-8")
    http.send_header("Cache-Control", cache)
    http.send_header("X-Robots-Tag", "noindex")
    http.send_header("Content-Length", str(len(body)))
    http.end_headers()
    http.wfile.write(body)
