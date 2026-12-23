"""Chaos provider: adds latency and fails randomly to exercise fallback paths."""

import asyncio
import random

from app.providers.base import (
    ProviderRequest,
    ProviderResponse,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.services.tokens import estimate_messages_tokens, estimate_tokens


class MockFlakyProvider:
    name = "mock_flaky"

    def __init__(
        self, failure_rate: float, latency_ms: int, rng: random.Random | None = None
    ) -> None:
        self._failure_rate = failure_rate
        self._latency_s = latency_ms / 1000
        self._rng = rng or random.Random()

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        await asyncio.sleep(self._latency_s)
        if self._rng.random() < self._failure_rate:
            if self._rng.random() < 0.5:
                raise ProviderTimeoutError("Simulated timeout from chaos provider")
            raise ProviderUnavailableError("Simulated outage from chaos provider")
        content = f"[{request.model}] Lucky! The flaky provider answered this time."
        return ProviderResponse(
            content=content,
            model=request.model,
            prompt_tokens=estimate_messages_tokens(request.messages),
            completion_tokens=estimate_tokens(content),
        )

    async def health(self) -> bool:
        return True
