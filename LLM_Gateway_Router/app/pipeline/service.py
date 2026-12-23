"""Facade the API uses to run the compiled graph."""

import asyncio
import time
from typing import Any

from app.schemas.common import CachePolicy
from app.schemas.openai import ChatCompletionRequest

from .state import GatewayState

RECURSION_LIMIT = 50  # far above the longest chain; guards against accidental loops


class GatewayTimeout(Exception):
    """The whole pipeline exceeded the gateway timeout."""


class GatewayService:
    def __init__(self, graph: Any, timeout_seconds: float) -> None:
        self._graph = graph
        self._timeout = timeout_seconds

    async def run(
        self,
        request: ChatCompletionRequest,
        *,
        request_id: str,
        api_key_id: str,
        cache_policy: CachePolicy,
    ) -> GatewayState:
        initial = GatewayState(
            request_id=request_id,
            api_key_id=api_key_id,
            request=request,
            cache_policy=cache_policy,
            started_at=time.perf_counter(),
        )
        try:
            async with asyncio.timeout(self._timeout):
                result = await self._graph.ainvoke(
                    initial, config={"recursion_limit": RECURSION_LIMIT}
                )
        except TimeoutError as exc:
            raise GatewayTimeout from exc
        return GatewayState.model_validate(result)
