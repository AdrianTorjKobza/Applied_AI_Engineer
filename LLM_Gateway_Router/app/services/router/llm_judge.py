"""LLM-as-judge classifier with a heuristic safety net."""

import asyncio
import logging
from collections.abc import Sequence

from pydantic import BaseModel, Field, ValidationError

from app.prompts import load_prompt
from app.providers.base import LLMProvider, ProviderError, ProviderRequest
from app.schemas.common import Tier
from app.schemas.gateway import RouteDecision
from app.schemas.openai import ChatMessage
from app.services.router.heuristic import HeuristicClassifier

logger = logging.getLogger(__name__)

MAX_TRANSCRIPT_CHARS = 4000


class JudgeVerdict(BaseModel):
    tier: Tier
    reason: str = Field(default="", max_length=200)


class LLMJudgeClassifier:
    """Asks a small model (e.g. qwen2.5:0.5b) for a structured verdict.

    Any timeout, provider error or malformed JSON falls back to the heuristic so routing
    never fails a request.
    """

    strategy = "llm_judge"

    def __init__(
        self,
        provider: LLMProvider,
        model: str,
        timeout_seconds: float,
        fallback: HeuristicClassifier,
        prompt_template: str | None = None,
    ) -> None:
        self._provider = provider
        self._model = model
        self._timeout = timeout_seconds
        self._fallback = fallback
        self._template = prompt_template or load_prompt("complexity_judge")

    async def classify(self, messages: Sequence[ChatMessage]) -> RouteDecision:
        request = ProviderRequest(
            model=self._model,
            messages=[ChatMessage(role="user", content=self._render(messages))],
            temperature=0,
            max_tokens=80,
            response_format=JudgeVerdict.model_json_schema(),
        )
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._provider.chat(request)
            verdict = JudgeVerdict.model_validate_json(response.content)
        except (ProviderError, TimeoutError, ValidationError) as exc:
            logger.warning("judge_fallback", extra={"error_type": type(exc).__name__})
            decision = self._fallback.score(messages)
            return decision.model_copy(
                update={"reasons": [*decision.reasons, f"judge_fallback:{type(exc).__name__}"]}
            )
        return RouteDecision(
            tier=verdict.tier, reasons=[verdict.reason[:80] or "judge"], strategy=self.strategy
        )

    def _render(self, messages: Sequence[ChatMessage]) -> str:
        transcript = "\n".join(f"{m.role.upper()}: {m.content}" for m in messages)
        # Keep the most recent part of long conversations.
        return self._template.replace("{{conversation}}", transcript[-MAX_TRANSCRIPT_CHARS:])
