"""Build the configured cache backend."""

from app.config import Settings
from app.services.cache.base import CacheBackend
from app.services.cache.memory import InMemoryLRUCache


def create_cache(settings: Settings) -> CacheBackend:
    if settings.cache_backend == "redis":
        from app.services.cache.redis_cache import RedisCache

        return RedisCache(settings.redis_url)
    return InMemoryLRUCache(max_entries=settings.cache_max_entries)
