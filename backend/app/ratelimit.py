"""Abuse protection: a sliding-window rate limiter and a login lockout, both in memory.

In-memory means per process: with several workers/instances each keeps its own counters, so the effective limit
is multiplied. That is acceptable for the single-container deployment shipped here; a shared store (Redis) is the
production upgrade (DECISIONS D31). Counters are not persisted across restarts.
"""
import math
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import Depends, Request

from app.errors import RateLimited
from app.models import User
from app.security import current_user


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: float) -> int | None:
        """Record a request. Returns None if allowed, else the seconds until a slot frees up."""
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= window_s:
                q.popleft()
            if len(q) >= limit:
                return max(1, math.ceil(window_s - (now - q[0])))
            q.append(now)
            return None

    def prune(self) -> None:  # drop empty keys so memory does not grow with every distinct client
        with self._lock:
            for k in [k for k, q in self._hits.items() if not q]:
                del self._hits[k]


class LoginGuard:
    """Locks a (email, IP) pair after too many failed sign-ins. Keyed on both so a stranger cannot lock the real
    owner out from another address (the usual lockout-as-denial-of-service problem); volume from one address is
    separately capped by the per-IP rate limit."""

    def __init__(self, max_failures: int, lockout_s: float, clock: Callable[[], float] = time.monotonic):
        self._max, self._lockout, self._clock = max_failures, lockout_s, clock
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str) -> int | None:
        now = self._clock()
        with self._lock:
            q = self._failures.get(key)
            if not q:
                return None
            while q and now - q[0] >= self._lockout:
                q.popleft()
            if len(q) >= self._max:
                return max(1, math.ceil(self._lockout - (now - q[0])))
            return None

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._failures.setdefault(key, deque()).append(self._clock())

    def record_success(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


def client_ip(request: Request) -> str:
    c = request.app.state.container
    if c.settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()  # first hop = original client (only trustworthy behind your own proxy)
    return request.client.host if request.client else "unknown"


def _enforce(request: Request, key: str, limit: int) -> None:
    c = request.app.state.container
    if not c.settings.rate_limit_enabled:
        return
    retry = c.limiter.hit(key, limit, 60.0)
    if retry is not None:
        raise RateLimited("Too many requests. Please slow down and try again shortly.", retry)


def limit_auth(request: Request) -> None:
    _enforce(request, f"auth:{client_ip(request)}", request.app.state.container.settings.rate_limit_auth_per_min)


def limit_chat(request: Request, user: User = Depends(current_user)) -> None:
    _enforce(request, f"chat:{user.id}", request.app.state.container.settings.rate_limit_chat_per_min)


def limit_upload(request: Request, user: User = Depends(current_user)) -> None:
    _enforce(request, f"upload:{user.id}", request.app.state.container.settings.rate_limit_upload_per_min)
