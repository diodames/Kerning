"""POST/GET /api/rebuild — alias for daily close, no fetch. Protected by CRON_SECRET."""

from http.server import BaseHTTPRequestHandler
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from kerning_lib.close import run_close  # noqa: E402
from kerning_lib.http import (  # noqa: E402
    log_internal,
    public_error,
    query_params,
    read_json_body,
    require_cron,
    send_json,
)


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        _run(self, force=False)

    def do_POST(self):
        body = read_json_body(self)
        q = query_params(self)
        force = bool(body.get("force")) or q.get("force") in ("1", "true", "yes")
        _run(self, date=body.get("date") or q.get("date"), force=force)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def _run(http, date=None, force=False):
    if not require_cron(http):
        return
    try:
        payload = run_close(date=date, force=force)
    except Exception as e:
        log_internal("api/rebuild", e)
        send_json(http, 500, public_error())
        return
    status = 202 if payload.get("status") == "running" else 200
    send_json(http, status, payload)
