from collections.abc import Iterable
from pathlib import Path

import pytest

from app.core.catalog import load_catalog
from app.providers.base import (
    ProviderBadRequestError,
    ProviderError,
    ProviderModelNotFoundError,
    ProviderRateLimitError,
    ProviderRequest,
    ProviderResponse,
    ProviderTimeoutError,
)
from app.providers.registry import ProviderRegistry
from app.schemas.openai import ChatMessage
from app.services.circuit_breaker import BreakerRegistry
from app.services.fallback import FallbackExecutor, RetryPolicy

CATALOG = load_catalog(Path(__file__).resolve().parents[2] / "config" / "models.yaml")
REQUEST = ProviderRequest(model="", messages=[ChatMessage(role="user", content="hi")])


class ScriptedProvider:
    """Raises/returns per model according to a script of outcomes."""

    def __init__(self, name: str, script: dict[str, Iterable[ProviderError | str]]) -> None:
        self.name = name
        self._script = {m: list(s) for m, s in script.items()}
        self.calls: list[str] = []

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        self.calls.append(request.model)
        outcome = self._script[request.model].pop(0)
        if isinstance(outcome, ProviderError):
            raise outcome
        return ProviderResponse(
            content=outcome, model=request.model, prompt_tokens=3, completion_tokens=2
        )

    async def health(self) -> bool:
        return True


def build(
    script: dict[str, Iterable[ProviderError | str]], max_retries: int = 2, threshold: int = 5
) -> tuple[FallbackExecutor, ScriptedProvider, list[float], BreakerRegistry]:
    ollama = ScriptedProvider("ollama", {k: v for k, v in script.items() if k.startswith("qwen")})
    cloud = ScriptedProvider(
        "mock_cloud", {k: v for k, v in script.items() if k.startswith("mock")}
    )
    registry = ProviderRegistry(
        CATALOG, {"ollama": ollama, "mock_cloud": cloud, "mock_flaky": cloud}
    )
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    breakers = BreakerRegistry(threshold, 30)
    executor = FallbackExecutor(
        registry, breakers, RetryPolicy(max_retries, 0.1, 2.0), sleep=fake_sleep
    )
    return executor, ollama, sleeps, breakers


async def test_transient_error_is_retried_then_succeeds() -> None:
    executor, _, sleeps, _ = build({"qwen2.5:7b": [ProviderTimeoutError("t"), "ok"]})
    result, attempts = await executor.execute(["qwen2.5:7b"], REQUEST)
    assert result is not None and result.content == "ok"
    assert attempts[0].tries == 2 and attempts[0].status == "success"
    assert len(sleeps) == 1 and 0.1 <= sleeps[0] <= 0.2  # base * 2^0 + jitter


async def test_retries_exhausted_falls_back_to_next_candidate() -> None:
    timeouts = [ProviderTimeoutError("t")] * 3
    executor, _, _, _ = build({"qwen2.5:7b": timeouts, "mock-premium": ["cloud answer"]})
    result, attempts = await executor.execute(["qwen2.5:7b", "mock-premium"], REQUEST)
    assert result is not None and result.model_used == "mock-premium"
    assert [a.status for a in attempts] == ["failed", "success"]
    assert attempts[0].tries == 3 and attempts[0].error_type == "timeout"


async def test_permanent_error_skips_without_retry() -> None:
    executor, ollama, sleeps, _ = build(
        {"qwen2.5:7b": [ProviderModelNotFoundError("missing")], "qwen2.5:1.5b": ["small"]}
    )
    result, _ = await executor.execute(["qwen2.5:7b", "qwen2.5:1.5b"], REQUEST)
    assert result is not None and result.model_used == "qwen2.5:1.5b"
    assert sleeps == []
    assert ollama.calls == ["qwen2.5:7b", "qwen2.5:1.5b"]


async def test_bad_request_aborts_chain() -> None:
    executor, ollama, _, _ = build(
        {"qwen2.5:7b": [ProviderBadRequestError("bad")], "qwen2.5:1.5b": ["x"]}
    )
    result, attempts = await executor.execute(["qwen2.5:7b", "qwen2.5:1.5b"], REQUEST)
    assert result is None
    assert len(attempts) == 1 and attempts[0].error_type == "bad_request"
    assert ollama.calls == ["qwen2.5:7b"]  # no retry, no fallback


async def test_rate_limit_honours_retry_after_capped() -> None:
    executor, _, sleeps, _ = build(
        {"qwen2.5:7b": [ProviderRateLimitError("slow down", retry_after=1.5), "ok"]}
    )
    await executor.execute(["qwen2.5:7b"], REQUEST)
    assert sleeps == [pytest.approx(1.5)]


async def test_open_circuit_skips_candidate() -> None:
    executor, ollama, _, breakers = build({"mock-premium": ["cloud"]}, threshold=1)
    breakers.get("qwen2.5:7b").record_failure()
    result, attempts = await executor.execute(["qwen2.5:7b", "mock-premium"], REQUEST)
    assert attempts[0].status == "skipped" and attempts[0].error_type == "circuit_open"
    assert result is not None and ollama.calls == []


async def test_failures_trip_the_breaker() -> None:
    errors = [ProviderModelNotFoundError("missing")] * 2
    executor, _, _, breakers = build({"qwen2.5:7b": errors}, threshold=2)
    await executor.try_candidate("qwen2.5:7b", REQUEST)
    await executor.try_candidate("qwen2.5:7b", REQUEST)
    assert breakers.get("qwen2.5:7b").snapshot()["state"] == "open"
