"""In-process sliding-window rate limiter (per user)."""

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.core.errors import RateLimitExceededError


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = per_minute
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= 60:
                hits.popleft()
            if len(hits) >= self._limit:
                raise RateLimitExceededError("Too many requests, try again in a minute")
            hits.append(now)
