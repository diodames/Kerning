"""Tiny helpers for Vercel Python function handlers."""

import json
import sys
from urllib.parse import parse_qs, urlparse

from kerning_lib.auth import cron_authorized

# Must match READ_VERSION in index.html. A different v= must not mint a new cache key.
READ_VERSION = "3"
_READ_KEYS = frozenset(("id", "v"))


def query_params(http):
    parsed = urlparse(http.path or "")
    return {k: (v[-1] if v else "") for k, v in parse_qs(parsed.query).items()}


def parse_read_query(query):
    """Return {id, v} for a legitimate /api/read query, else None.

    Only `id` and optional `v` are allowed. Duplicate keys, unknown keys, and a
    `v` other than READ_VERSION are rejected so they cannot bypass the CDN cache.
    """
    parsed = parse_qs(query or "", keep_blank_values=True)
    if not parsed or "id" not in parsed:
        return None
    if set(parsed) - _READ_KEYS:
        return None
    if any(len(vals) != 1 for vals in parsed.values()):
        return None
    version = parsed["v"][0] if "v" in parsed else None
    if version is not None and version != READ_VERSION:
        return None
    return {"id": parsed["id"][0], "v": version}


def read_json_body(http):
    length = int(http.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = http.rfile.read(length)
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def send_json(http, status, payload):
    body = json.dumps(payload).encode("utf-8")
    http.send_response(status)
    http.send_header("Content-Type", "application/json; charset=utf-8")
    http.send_header("Cache-Control", "no-store")
    http.send_header("Content-Length", str(len(body)))
    http.end_headers()
    http.wfile.write(body)


def require_cron(http):
    if cron_authorized(http.headers):
        return True
    send_json(http, 401, {"error": "unauthorized"})
    return False


def log_internal(label, exc):
    """Log an exception class and a short message. Never send this to the client."""
    msg = str(exc).replace("\n", " ")[:300]
    sys.stderr.write("%s: %s: %s\n" % (label, type(exc).__name__, msg))


def public_error():
    return {"error": "server-error"}
