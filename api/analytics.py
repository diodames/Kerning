"""GET /api/analytics — historical jobs day stats + article close-day series."""

from http.server import BaseHTTPRequestHandler
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from kerning_lib.analytics_source import (  # noqa: E402
    DEFAULT_JOBS_DAYS,
    MAX_JOBS_DAYS,
    build_analytics_payload,
)
from kerning_lib.http import log_internal, public_error, query_params  # noqa: E402

EDGE_CACHE = "public, max-age=60, s-maxage=300, stale-while-revalidate=120"


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = query_params(self)
        raw_days = q.get("days") or str(DEFAULT_JOBS_DAYS)
        try:
            days = int(raw_days)
        except ValueError:
            _send(self, 400, {"error": "bad-days"})
            return
        days = min(MAX_JOBS_DAYS, max(1, days))
        try:
            data = build_analytics_payload(days=days)
        except Exception as e:
            log_internal("api/analytics", e)
            _send(self, 500, public_error())
            return
        _send(self, 200, data, cache=EDGE_CACHE)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def _send(http, status, payload, cache="no-store"):
    body = json.dumps(payload).encode("utf-8")
    http.send_response(status)
    http.send_header("Content-Type", "application/json; charset=utf-8")
    http.send_header("Cache-Control", cache)
    http.send_header("Content-Length", str(len(body)))
    http.end_headers()
    http.wfile.write(body)
