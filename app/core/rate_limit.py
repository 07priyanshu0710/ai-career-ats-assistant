import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Deque, Dict

from fastapi import HTTPException, Request, status

# Registry of live limiter instances, used to reset state between tests.
_ALL_LIMITERS: set = set()


def clear_all_rate_limiters() -> None:
    for limiter in _ALL_LIMITERS:
        limiter.clear_all()


class RateLimiter:
    """
    Sliding-window per-key attempt limiter (in-memory, per-process).

    The caller decides which attempts count: record() every request (e.g.
    registration) or only on failure (e.g. login). Stale entries are pruned
    lazily once per window so one-off keys do not grow memory unbounded.
    """

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._last_sweep = 0.0
        _ALL_LIMITERS.add(self)

    @property
    def buckets(self) -> Dict[str, Deque[float]]:
        return self._buckets

    def is_limited(self, key: str) -> bool:
        """Return True when the key has already reached the limit without recording."""
        now = time.monotonic()
        window = self._buckets.get(key)
        if not window:
            return False
        while window and now - window[0] > self.window_seconds:
            window.popleft()
        if not window:
            del self._buckets[key]
            return False
        return len(window) >= self.limit

    def record(self, key: str) -> bool:
        """
        Records an attempt for the key and returns True when the key is
        now over the limit (the caller should reject the request).
        """
        now = time.monotonic()
        if now - self._last_sweep >= self.window_seconds:
            self._last_sweep = now
            self._prune(now)
        window = self._buckets[key]
        while window and now - window[0] > self.window_seconds:
            window.popleft()
        window.append(now)
        return len(window) > self.limit

    def clear(self, key: str) -> None:
        self._buckets.pop(key, None)

    def clear_all(self) -> None:
        self._buckets.clear()

    def _prune(self, now: float) -> None:
        for key in list(self._buckets):
            window = self._buckets[key]
            while window and now - window[0] > self.window_seconds:
                window.popleft()
            if not window:
                del self._buckets[key]


def client_key(request: Request) -> str:
    """
    Per-client bucket key.

    NOTE: request.client.host is the TCP peer address. Behind a reverse
    proxy (nginx/traefik) every client appears to come from the proxy, so
    use a trusted X-Forwarded-For header in that deployment instead.
    """
    return request.client.host if request.client else "unknown"


def reject_if_limited(
    limiter: RateLimiter,
    request: Request,
    detail: str,
    *,
    key: str | None = None,
) -> None:
    """Records an attempt and raises 429 when the key is over the limit."""
    if limiter.record(key or client_key(request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(limiter.window_seconds)},
        )


class DailyQuotaLimiter:
    """
    Per-UTC-day request budget limiter (in-memory, per-process).

    Prevents a single user or sudden burst from exhausting low daily external
    quotas (such as OpenRouter's 50 free requests/day cap). Counts reset when
    the UTC date rolls over.
    """

    def __init__(self) -> None:
        self._day: str = ""
        self._counts: Dict[str, int] = defaultdict(int)
        _ALL_LIMITERS.add(self)

    def _rollover_if_needed(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._day != today:
            self._day = today
            self._counts.clear()

    def would_exceed(self, key: str, limit: int) -> bool:
        """Return True if consuming one unit for `key` would exceed `limit`."""
        if limit <= 0:
            return False
        self._rollover_if_needed()
        return self._counts[key] >= limit

    def consume(self, key: str, limit: int) -> bool:
        """
        Attempt to consume one unit for `key` up to `limit`.
        Returns True if the limit is exceeded (caller should reject with 429).
        """
        if limit <= 0:
            return False
        if self.would_exceed(key, limit):
            return True
        self._counts[key] += 1
        return False

    def clear_all(self) -> None:
        self._day = ""
        self._counts.clear()
