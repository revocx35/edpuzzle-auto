"""URL validation: only Edpuzzle assignment links are accepted."""
from __future__ import annotations

import re
from urllib.parse import urlparse

ASSIGNMENT_PATH = re.compile(r"^/assignments/[A-Za-z0-9_-]{4,}(/|$)")
ALLOWED_HOSTS = ("edpuzzle.com",)
# The rehearsal page is served by this app on loopback and used only by /api/selftest.
SELFTEST_PATH = "/fixture"


class BadUrl(ValueError):
    pass


def is_allowed_host(host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def check(url: str) -> str:
    """Return the canonical assignment URL or raise BadUrl with a user-facing reason."""
    raw = (url or "").strip()
    if not raw:
        raise BadUrl("Paste an Edpuzzle assignment link.")
    if not re.match(r"^https?://", raw, re.IGNORECASE):
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise BadUrl("Only http(s) links are supported.")
    if parsed.hostname in ("127.0.0.1", "localhost") and parsed.path == SELFTEST_PATH:
        return parsed.geturl()
    if not is_allowed_host(parsed.hostname or ""):
        raise BadUrl("That is not an Edpuzzle link — the host must be edpuzzle.com.")
    if not ASSIGNMENT_PATH.match(parsed.path or ""):
        raise BadUrl("That is not an assignment link — it should look like "
                     "https://edpuzzle.com/assignments/<id>/watch.")
    if parsed.scheme == "http":
        parsed = parsed._replace(scheme="https")
    return parsed.geturl()
