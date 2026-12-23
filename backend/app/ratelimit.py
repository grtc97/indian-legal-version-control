"""Per-visitor limit on the endpoints that can call Gemini: a small sliding window in memory.

It starts empty whenever the instance restarts, and it is per instance (deploy.sh runs one). It only smooths bursts; the daily
token budget (usage.py) is what limits spending.

Whose request is it? Measured on the live site (24 Dec 2026), X-Forwarded-For is:
  lexdiff.web.app        "visitor, relay": a typed header is replaced, and the relay changes with almost every request
  the Cloud Run URL      "visitor", or "typed, visitor" if the visitor sends the header themselves
So the visitor is the second entry from the end (LEXDIFF_TRUSTED_HOPS = 2), or the only one. On the Cloud Run URL that entry can be
typed, so the last entry, which nobody can type, has a limit of its own: higher, because visitors can share a relay.
Addresses are never logged, only how many there were.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
from collections import deque

from fastapi import Request
from fastapi.responses import JSONResponse

from .config import settings

log = logging.getLogger(__name__)
WINDOW_S = 60
SHARED = 6  # times the visitor's limit, for everyone arriving from the same last address
MAX_VISITORS = 10_000  # remembered at once, so made-up addresses cannot fill the memory
LIMITED = {  # name -> method and path. Each has its own count, so reading explanations does not use up a visitor's scans
    "upload": ("POST", re.compile(r"/api/analyze")),
    "sample": ("POST", re.compile(r"/api/analyze/sample/[^/]+")),
    "precedent": ("POST", re.compile(r"/api/precedents/impact")),
    "explain": ("GET", re.compile(r"/api/law/[^/]+/[^/]+/explain")),
}


class RateLimiter:
    """At most `limit` requests per key in any 60 seconds."""

    def __init__(self) -> None:
        self._seen: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def wait_for(self, key: str, limit: int) -> int:
        """0 and count the request, or the seconds until the next one is allowed (refused requests are not counted)."""
        now = time.monotonic()
        with self._lock:
            recent = self._seen.pop(key, None) or deque()
            self._seen[key] = recent  # moved to the end: the front is whoever has been quiet longest
            while recent and now - recent[0] >= WINDOW_S:
                recent.popleft()
            if len(recent) >= limit:
                return int(WINDOW_S - (now - recent[0])) + 1
            recent.append(now)
            if len(self._seen) > MAX_VISITORS:
                del self._seen[next(iter(self._seen))]
            return 0

    def clear(self) -> None:
        with self._lock:
            self._seen.clear()


visitors = RateLimiter()


def _forwarded(request: Request) -> list[str]:
    return [part.strip() for line in request.headers.getlist("x-forwarded-for") for part in line.split(",") if part.strip()]


def visitor(request: Request) -> str:
    """The visitor's network address, as seen by the proxies we trust."""
    return _address(request, settings.trusted_hops)


def _address(request: Request, hops: int) -> str:
    chain = _forwarded(request)
    if chain and hops > 0:
        address = chain[-min(hops, len(chain))]
    else:
        address = request.client.host if request.client else "unknown"
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address[:64]
    # One home or phone owns a whole IPv6 /64 and can change address inside it at will.
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)


def wait_for(limiter: RateLimiter, request: Request, limit: int, shared_limit: int, name: str = "") -> int:
    """0, or the seconds this visitor must wait. Someone typing a new address each time still meets the limit of the last address."""
    return (limiter.wait_for(f"{name}|{visitor(request)}", limit)
            or limiter.wait_for(f"{name}|last|{_address(request, min(settings.trusted_hops, 1))}", shared_limit))


def refuse_if_too_fast(request: Request) -> JSONResponse | None:
    """A friendly 429 for a visitor over the limit, or None. Runs before the body is read, so a refused upload costs nothing."""
    limit = settings.rate_limit_per_minute
    name = next((n for n, (method, path) in LIMITED.items()
                 if request.method == method and path.fullmatch(request.url.path)), None)
    if name is None or limit <= 0:
        return None
    log.info("limited endpoint=%s forwarded_hops=%d", name, len(_forwarded(request)))
    wait = wait_for(visitors, request, limit, SHARED * limit, name)
    if not wait:
        return None
    return JSONResponse(status_code=429, headers={"Retry-After": str(wait), "Cache-Control": "no-store"},
                        content={"detail": f"You are going a little fast. Please try again in {wait} seconds."})
