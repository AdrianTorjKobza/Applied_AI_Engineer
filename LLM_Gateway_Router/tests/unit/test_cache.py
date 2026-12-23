from app.schemas.gateway import CachedEntry, CompletionResult
from app.schemas.openai import ChatCompletionRequest
from app.services.cache.keys import build_cache_key, is_cacheable
from app.services.cache.memory import InMemoryLRUCache


def req(content: str = "hi", **kw: object) -> ChatCompletionRequest:
    return ChatCompletionRequest.model_validate(
        {"messages": [{"role": "user", "content": content}], "temperature": 0, **kw}
    )


def entry(text: str = "x") -> CachedEntry:
    return CachedEntry(
        result=CompletionResult(
            content=text, model_used="m", provider="p", prompt_tokens=1, completion_tokens=1
        ),
        tier="easy",
        route_reason="r",
    )


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_key_is_stable_and_whitespace_insensitive() -> None:
    assert build_cache_key(req("hello")) == build_cache_key(req("  hello \n"))


def test_key_changes_with_parameters() -> None:
    base = build_cache_key(req())
    assert base != build_cache_key(req(max_tokens=10))
    assert base != build_cache_key(req(model="smart"))
    assert base != build_cache_key(req(temperature=0.5))


def test_cacheability_rules() -> None:
    assert is_cacheable(req(), "default")
    assert not is_cacheable(req(temperature=0.7), "default")
    assert is_cacheable(req(temperature=0.7), "force")
    assert not is_cacheable(req(), "bypass")


async def test_lru_eviction() -> None:
    cache = InMemoryLRUCache(max_entries=2)
    await cache.set("a", entry(), 60)
    await cache.set("b", entry(), 60)
    await cache.get("a")  # 'a' becomes most recently used
    await cache.set("c", entry(), 60)
    assert await cache.get("b") is None
    assert await cache.get("a") is not None
    assert await cache.size() == 2


async def test_ttl_expiry() -> None:
    clock = FakeClock()
    cache = InMemoryLRUCache(max_entries=10, clock=clock)
    await cache.set("k", entry(), ttl_seconds=10)
    clock.now = 9.9
    assert await cache.get("k") is not None
    clock.now = 10.0
    assert await cache.get("k") is None


async def test_clear() -> None:
    cache = InMemoryLRUCache(max_entries=10)
    await cache.set("k", entry(), 10)
    assert await cache.clear() == 1
    assert await cache.size() == 0
