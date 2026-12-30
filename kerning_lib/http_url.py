"""Allow only absolute http(s) URLs with a host and no whitespace."""

from urllib.parse import urlparse


def is_http_url(value):
    raw = "" if value is None else str(value)
    if not raw or any(ch.isspace() for ch in raw):
        return False
    try:
        parsed = urlparse(raw)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    return bool(parsed.netloc)
