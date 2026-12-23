"""Cache backend interface."""

from typing import Protocol

from app.schemas.gateway import CachedEntry


class CacheBackend(Protocol):
    name: str

    async def get(self, key: str) -> CachedEntry | None: ...

    async def set(self, key: str, value: CachedEntry, ttl_seconds: int) -> None: ...

    async def clear(self) -> int: ...

    async def size(self) -> int: ...

    async def close(self) -> None: ...
