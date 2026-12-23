"""Redis cache backend (optional dependency: ``pip install .[redis]``)."""

import logging
from typing import Any

from pydantic import ValidationError

from app.schemas.gateway import CachedEntry
from app.services.cache.keys import KEY_PREFIX

logger = logging.getLogger(__name__)


class RedisCache:
    """Shared cache across gateway replicas.

    Redis failures are logged and treated as cache misses: the cache must never fail a
    request.
    """

    name = "redis"

    def __init__(self, url: str) -> None:
        import redis.asyncio as redis_asyncio  # lazy: optional dependency
        from redis.exceptions import RedisError

        self._client: Any = redis_asyncio.from_url(url, socket_connect_timeout=1, socket_timeout=1)
        self._errors: tuple[type[Exception], ...] = (RedisError, OSError)

    async def get(self, key: str) -> CachedEntry | None:
        try:
            raw = await self._client.get(key)
        except self._errors:
            logger.warning("cache_get_failed", extra={"backend": self.name})
            return None
        if raw is None:
            return None
        try:
            return CachedEntry.model_validate_json(raw)
        except ValidationError:
            return None  # stale schema; overwrite on next set

    async def set(self, key: str, value: CachedEntry, ttl_seconds: int) -> None:
        try:
            await self._client.set(key, value.model_dump_json(), ex=ttl_seconds)
        except self._errors:
            logger.warning("cache_set_failed", extra={"backend": self.name})

    async def clear(self) -> int:
        count = 0
        try:
            async for key in self._client.scan_iter(match=f"{KEY_PREFIX}*"):
                count += int(await self._client.delete(key))
        except self._errors:
            logger.warning("cache_clear_failed", extra={"backend": self.name})
        return count

    async def size(self) -> int:
        count = 0
        try:
            async for _ in self._client.scan_iter(match=f"{KEY_PREFIX}*"):
                count += 1
        except self._errors:
            return -1
        return count

    async def close(self) -> None:
        await self._client.aclose()
