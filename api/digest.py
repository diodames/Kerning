"""GET /api/digest — the digest GitHub Actions commits to the `data` branch."""

from http.server import BaseHTTPRequestHandler
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from kerning_lib.digest_source import fetch_digest  # noqa: E402
from kerning_lib.http import log_internal, public_error  # noqa: E402

# Digest changes once a night. Keep the shared cache short so a late close
# is visible within a couple of minutes — not held for a day via SWR.
EDGE_CACHE = "public, max-age=30, s-maxage=120, stale-while-revalidate=60"


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            data = fetch_digest()
        except Exception as e:
            log_internal("api/digest", e)
            _send(self, 500, public_error())
            return
        if data is None:
            _send(self, 404, {"error": "digest-missing"})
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
