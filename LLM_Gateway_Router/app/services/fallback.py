"""Retry + backoff + circuit breaker around a single candidate model."""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from app.providers.base import ProviderBadRequestError, ProviderError, ProviderRequest
from app.providers.registry import ProviderRegistry
from app.schemas.gateway import AttemptRecord, CompletionResult
from app.services.circuit_breaker import BreakerRegistry

logger = logging.getLogger(__name__)

SleepFn = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 2
    backoff_base_seconds: float = 0.25
    backoff_max_seconds: float = 4.0


@dataclass(frozen=True)
class CandidateOutcome:
    attempt: AttemptRecord
    result: CompletionResult | None = None
    fatal_error: str | None = None  # request itself is invalid: stop the chain


class FallbackExecutor:
    """Runs one candidate with retries; the pipeline walks the chain.

    * Transient errors (timeouts, outages, 429/5xx) are retried with exponential backoff
      and jitter, honouring ``Retry-After``.
    * Permanent errors (model missing, malformed output) skip to the next candidate.
    * Bad requests abort the chain, because no other model will accept them either.
    """

    def __init__(
        self,
        registry: ProviderRegistry,
        breakers: BreakerRegistry,
        policy: RetryPolicy,
        *,
        sleep: SleepFn = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self._registry = registry
        self._breakers = breakers
        self._policy = policy
        self._sleep = sleep
        self._rng = rng or random.Random()

    async def try_candidate(self, model: str, request: ProviderRequest) -> CandidateOutcome:
        provider = self._registry.get(model)
        breaker = self._breakers.get(model)
        if not breaker.allow_request():
            return CandidateOutcome(
                AttemptRecord(
                    model=model, provider=provider.name, status="skipped", error_type="circuit_open"
                )
            )

        call = request.model_copy(update={"model": model})
        started = time.perf_counter()
        tries = 0
        while True:
            tries += 1
            try:
                response = await provider.chat(call)
            except ProviderBadRequestError as exc:
                breaker.record_success()  # the backend answered; the request is the problem
                return CandidateOutcome(
                    self._attempt(model, provider.name, "failed", exc.error_type, tries, started),
                    fatal_error=str(exc),
                )
            except ProviderError as exc:
                if exc.transient and tries <= self._policy.max_retries:
                    await self._sleep(self._backoff(tries, exc.retry_after))
                    continue
                breaker.record_failure()
                logger.warning(
                    "candidate_failed",
                    extra={"model": model, "error_type": exc.error_type, "tries": tries},
                )
                return CandidateOutcome(
                    self._attempt(model, provider.name, "failed", exc.error_type, tries, started)
                )
            breaker.record_success()
            result = CompletionResult(
                content=response.content,
                model_used=model,
                provider=provider.name,
                finish_reason=response.finish_reason,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
            )
            return CandidateOutcome(
                self._attempt(model, provider.name, "success", None, tries, started), result
            )

    async def execute(
        self, chain: Sequence[str], request: ProviderRequest
    ) -> tuple[CompletionResult | None, list[AttemptRecord]]:
        """Convenience: walk a whole chain (the LangGraph pipeline does this step by step)."""
        attempts: list[AttemptRecord] = []
        for model in chain:
            outcome = await self.try_candidate(model, request)
            attempts.append(outcome.attempt)
            if outcome.result is not None or outcome.fatal_error is not None:
                return outcome.result, attempts
        return None, attempts

    def _backoff(self, tries: int, retry_after: float | None) -> float:
        base = self._policy.backoff_base_seconds
        delay: float = base * 2 ** (tries - 1) + self._rng.uniform(0, base)
        if retry_after is not None:
            delay = max(delay, retry_after)
        return min(delay, self._policy.backoff_max_seconds)

    @staticmethod
    def _attempt(
        model: str, provider: str, status: str, error_type: str | None, tries: int, started: float
    ) -> AttemptRecord:
        return AttemptRecord.model_validate(
            {
                "model": model,
                "provider": provider,
                "status": status,
                "error_type": error_type,
                "tries": tries,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        )
