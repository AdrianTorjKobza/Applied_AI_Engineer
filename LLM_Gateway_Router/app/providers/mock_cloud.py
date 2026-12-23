"""Mocked 'premium cloud' model: no network, deterministic output, priced high."""

import asyncio

from app.providers.base import ProviderRequest, ProviderResponse
from app.services.tokens import estimate_messages_tokens, estimate_tokens


class MockCloudProvider:
    """Stands in for a paid API so cost tracking and fallback have something to show."""

    name = "mock_cloud"

    def __init__(self, latency_ms: int = 150) -> None:
        self._latency_s = latency_ms / 1000

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        await asyncio.sleep(self._latency_s)
        last_user = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        preview = " ".join(last_user.split())[:160]
        content = (
            f"[{request.model}] Mocked premium-model answer. In production this call would go "
            f'to a paid cloud API. You asked: "{preview}"'
        )
        return ProviderResponse(
            content=content,
            model=request.model,
            prompt_tokens=estimate_messages_tokens(request.messages),
            completion_tokens=estimate_tokens(content),
        )

    async def health(self) -> bool:
        return True
