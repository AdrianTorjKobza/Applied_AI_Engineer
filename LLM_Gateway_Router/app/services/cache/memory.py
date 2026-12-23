"""In-process LRU cache with per-entry TTL."""

import time
from collections import OrderedDict
from collections.abc import Callable

from app.schemas.gateway import CachedEntry


class InMemoryLRUCache:
    """Zero-setup default backend.

    Methods never ``await`` internally, so they are atomic on the event loop and no lock
    is needed.
    """

    name = "memory"

    def __init__(self, max_entries: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._max = max_entries
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, CachedEntry]] = OrderedDict()

    async def get(self, key: str) -> CachedEntry | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires_at, value = item
        if self._clock() >= expires_at:
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    async def set(self, key: str, value: CachedEntry, ttl_seconds: int) -> None:
        self._data[key] = (self._clock() + ttl_seconds, value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)

    async def clear(self) -> int:
        count = len(self._data)
        self._data.clear()
        return count

    async def size(self) -> int:
        return len(self._data)

    async def close(self) -> None:
        return None
