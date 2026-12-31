#!/usr/bin/env python3
"""
Serve the Kerning reading app. Digest windows are closed by
kerning_fetch.py (collect, then close) or the nightly LaunchAgent.

    python3 kerning_serve.py
    python3 kerning_serve.py --port 8000

POST /rebuild (localhost only) runs kerning_fetch.py --if-stale and waits.
The reader does not call that on open; it only loads digest.json.

GET /api/read?id=<12 hex> answers the in-site reader from the local
digest.json, like the Vercel function.

GET /api/jobs serves local data/jobs.json (or jobs.json beside the script).
GET /api/analytics serves historical jobs day stats + close-day series.
"""

import argparse
import json
import os
import subprocess
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

_HERE = os.path.dirname(os.path.abspath(__file__))
_FETCH = os.path.join(_HERE, "kerning_fetch.py")
_DIGEST = os.path.join(_HERE, "digest.json")
_JOBS_CANDIDATES = (
    os.path.join(_HERE, "jobs.json"),
    os.path.join(_HERE, "data", "jobs.json"),
)

from kerning_fetch import digest_current  # noqa: E402
from kerning_lib.http import log_internal, public_error  # noqa: E402

STATIC_OK = {
    "/index.html", "/digest.json", "/digest.md", "/accounts.txt",
    "/bsky-accounts.txt", "/substack.txt", "/favicon.svg", "/favicon.png",
    "/favicon.ico", "/apple-touch-icon.png", "/og-image.png", "/llms.txt",
    "/taste.js", "/merge.js", "/reader.js", "/jobs-filter.js", "/analytics.js",
    "/vendor/supabase-js-2.121.0.umd.js",
}


def _is_loopback(host):
    return host in ("127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1")


def safe_static_path(raw_path):
    """Return an allowlisted file path, or None if the request must 404."""
    path = unquote((raw_path or "").split("?", 1)[0])
    if not path.startswith("/") or "\x00" in path:
        return None
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    if path in ("/", ""):
        return "/index.html"
    trimmed = path.rstrip("/") or "/"
    if trimmed == "/jobs":
        return "/index.html"
    if path in STATIC_OK:
        return path
    return None


def rebuild_request_ok(client_host, headers):
    """POST /rebuild is loopback-only and rejects a foreign Host or Origin."""
    if not _is_loopback(client_host):
        return False
    host = ""
    origin = ""
    if headers is not None and hasattr(headers, "get"):
        host = headers.get("Host") or headers.get("host") or ""
        origin = headers.get("Origin") or headers.get("origin") or ""
    hostname = host.rsplit("]", 1)[-1]
    if hostname.startswith(":"):
        hostname = host
    if host.startswith("["):
        hostname = host[1:].split("]", 1)[0]
    else:
        hostname = host.split(":")[0]
    if hostname.lower() not in ("127.0.0.1", "localhost", "::1"):
        return False
    if not origin:
        return True
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https"):
        return False
    if (parsed.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
        return False
    return parsed.netloc.lower() == host.lower()


class Handler(SimpleHTTPRequestHandler):
    def _serve_allowed_static(self):
        target = safe_static_path(self.path)
        if target is None:
            self.send_error(404)
            return
        query = self.path.split("?", 1)[1] if "?" in self.path else ""
        self.path = target + (("?" + query) if query else "")
        if self.command == "HEAD":
            super().do_HEAD()
        else:
            super().do_GET()

    def do_HEAD(self):
        path = unquote(self.path.split("?", 1)[0]).rstrip("/")
        if path in ("/api/read", "/api/jobs", "/api/analytics"):
            self.send_error(405)
            return
        self._serve_allowed_static()

    def do_GET(self):
        path = unquote(self.path.split("?", 1)[0]).rstrip("/")
        if path == "/api/read":
            self._read()
            return
        if path == "/api/jobs":
            self._jobs()
            return
        if path == "/api/analytics":
            self._analytics()
            return
        self._serve_allowed_static()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def _jobs(self):
        for path in _JOBS_CANDIDATES:
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                self._json(500, {"error": "jobs-unreadable"})
                return
            if not isinstance(data, dict):
                self._json(500, {"error": "jobs-bad-shape"})
                return
            self._json(200, data)
            return
        self._json(404, {"error": "jobs-missing"})

    def _analytics(self):
        from kerning_lib.analytics_source import (
            DEFAULT_JOBS_DAYS,
            MAX_JOBS_DAYS,
            build_analytics_payload,
        )
        q = parse_qs(urlparse(self.path).query)
        raw = (q.get("days") or [str(DEFAULT_JOBS_DAYS)])[-1]
        try:
            days = int(raw)
        except ValueError:
            self._json(400, {"error": "bad-days"})
            return
        days = min(MAX_JOBS_DAYS, max(1, days))
        try:
            self._json(200, build_analytics_payload(days=days))
        except Exception as e:
            log_internal("serve/analytics", e)
            self._json(500, public_error())

    def _read(self):
        try:
            from kerning_lib.reader import ID_RE, find_item, read_item
        except ImportError as e:
            log_internal("serve/read", e)
            self._json(501, {"error": "reader-unavailable"})
            return
        from kerning_lib.http import parse_read_query
        parsed = parse_read_query(urlparse(self.path).query)
        if parsed is None:
            self._json(400, {"error": "bad-query"})
            return
        item_id = parsed["id"]
        if not ID_RE.match(item_id):
            self._json(400, {"error": "bad-id"})
            return
        try:
            with open(_DIGEST, encoding="utf-8") as fh:
                digest = json.load(fh)
        except (OSError, ValueError):
            digest = None
        item = find_item(digest, item_id)
        if item is None:
            self._json(404, {"error": "not-in-digest"})
            return
        self._json(200, read_item(item))

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path != "/rebuild":
            self.send_error(404)
            return
        if not rebuild_request_ok(self.client_address[0], self.headers):
            self.send_error(403, "rebuild is local only")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        try:
            payload = rebuild()
        except Exception as e:
            log_internal("serve/rebuild", e)
            self._json(500, {"rebuilt": False, "error": "server-error"})
            return
        self._json(200, payload)

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def rebuild():
    if digest_current(_DIGEST):
        print("rebuild: digest current, skip", file=sys.stderr)
        return {"rebuilt": False}
    print("rebuild: starting kerning_fetch.py --if-stale", file=sys.stderr)
    try:
        run = subprocess.run(
            [sys.executable, _FETCH, "--limit", "12", "--if-stale"],
            cwd=_HERE,
            timeout=280,
        )
    except subprocess.TimeoutExpired as e:
        print("rebuild: kerning_fetch.py timed out", file=sys.stderr)
        raise RuntimeError("kerning_fetch.py timed out") from e
    if run.returncode != 0:
        print("rebuild: kerning_fetch.py exited %s" % run.returncode, file=sys.stderr)
        raise RuntimeError("kerning_fetch.py exited %s" % run.returncode)
    print("rebuild: done", file=sys.stderr)
    return {"rebuilt": True}


def main():
    ap = argparse.ArgumentParser(description="Serve Kerning and rebuild a stale digest.")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()
    handler = partial(Handler, directory=_HERE)
    httpd = ThreadingHTTPServer((args.bind, args.port), handler)
    print("Kerning at http://%s:%s/index.html" % (args.bind, args.port),
          file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
