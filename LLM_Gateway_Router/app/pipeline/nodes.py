"""Graph nodes: thin wrappers that delegate to framework-independent services."""

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from app.core.catalog import ModelCatalog
from app.providers.base import ProviderRequest
from app.schemas.gateway import CachedEntry, GatewayErrorInfo
from app.schemas.usage import UsageEvent
from app.services.cache.base import CacheBackend
from app.services.cache.keys import build_cache_key, is_cacheable
from app.services.cost import CostTracker, PricingTable
from app.services.fallback import FallbackExecutor
from app.services.router.base import ComplexityClassifier

from .state import GatewayState

logger = logging.getLogger(__name__)

Update = dict[str, Any]


@dataclass
class RuntimeFlags:
    """Mutable runtime switches (toggled from the playground)."""

    chaos_enabled: bool = False


@dataclass
class GatewayNodes:
    catalog: ModelCatalog
    cache: CacheBackend
    cache_ttl_seconds: int
    classifier: ComplexityClassifier
    executor: FallbackExecutor
    pricing: PricingTable
    tracker: CostTracker
    flags: RuntimeFlags = field(default_factory=RuntimeFlags)

    # ---- nodes -------------------------------------------------------------------------

    async def check_cache(self, state: GatewayState) -> Update:
        if not is_cacheable(state.request, state.cache_policy):
            return {"cache_status": "BYPASS"}
        key = build_cache_key(state.request)
        entry = await self.cache.get(key)
        if entry is None:
            return {"cache_key": key, "cache_status": "MISS"}
        return {
            "cache_key": key,
            "cache_status": "HIT",
            "completion": entry.result,
            "tier": entry.tier,
            "route_reason": entry.route_reason,
        }

    async def classify(self, state: GatewayState) -> Update:
        model = state.request.model
        if model == "auto":
            decision = await self.classifier.classify(state.request.messages)
            return {"tier": decision.tier, "route_reason": decision.reason_text}
        if model in self.catalog.aliases:
            return {"tier": self.catalog.aliases[model], "route_reason": f"alias:{model}"}
        return {"tier": None, "route_reason": "explicit_model"}

    async def select_chain(self, state: GatewayState) -> Update:
        if state.tier is not None:
            chain = list(self.catalog.tiers[state.tier])
        else:
            # Explicit model first, then the hard tier as a safety net.
            requested = state.request.model
            chain = [requested, *(m for m in self.catalog.tiers["hard"] if m != requested)]
        if self.flags.chaos_enabled:
            chaos = self.catalog.chaos_model
            chain = [chaos, *(m for m in chain if m != chaos)]
        return {"candidates": chain, "candidate_index": 0}

    async def call_provider(self, state: GatewayState) -> Update:
        model = state.candidates[state.candidate_index]
        req = state.request
        outcome = await self.executor.try_candidate(
            model,
            ProviderRequest(
                model=model,
                messages=req.messages,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                top_p=req.top_p,
            ),
        )
        attempts = [*state.attempts, outcome.attempt]
        if outcome.result is not None:
            return {"attempts": attempts, "completion": outcome.result}
        if outcome.fatal_error is not None:
            error = GatewayErrorInfo(
                code="invalid_request", status_code=400, message=outcome.fatal_error
            )
            return {"attempts": attempts, "error": error}
        return {"attempts": attempts, "candidate_index": state.candidate_index + 1}

    async def store_cache(self, state: GatewayState) -> Update:
        if state.cache_status == "MISS" and state.cache_key and state.completion:
            entry = CachedEntry(
                result=state.completion, tier=state.tier, route_reason=state.route_reason
            )
            await self.cache.set(state.cache_key, entry, self.cache_ttl_seconds)
        return {}

    async def fail(self, state: GatewayState) -> Update:
        tried = ", ".join(f"{a.model}={a.error_type}" for a in state.attempts) or "none"
        return {
            "error": GatewayErrorInfo(
                code="all_providers_failed",
                status_code=502,
                message=f"All candidate models failed ({tried}).",
            )
        }

    async def record_usage(self, state: GatewayState) -> Update:
        latency_ms = int((time.perf_counter() - state.started_at) * 1000)
        result = state.completion
        cost = Decimal("0")
        baseline = Decimal("0")
        if result is not None:
            baseline = self.pricing.cost(
                self.catalog.baseline_model, result.prompt_tokens, result.completion_tokens
            )
            if state.cache_status != "HIT":
                cost = self.pricing.cost(
                    result.model_used, result.prompt_tokens, result.completion_tokens
                )
        event = UsageEvent(
            request_id=state.request_id,
            created_at=datetime.now(UTC),
            api_key_id=state.api_key_id,
            tier=state.tier,
            route_reason=state.route_reason[:255],
            model_requested=state.request.model,
            model_used=result.model_used if result else None,
            provider=result.provider if result else None,
            prompt_tokens=result.prompt_tokens if result else 0,
            completion_tokens=result.completion_tokens if result else 0,
            cost_usd=cost,
            baseline_cost_usd=baseline,
            latency_ms=latency_ms,
            cache_hit=state.cache_status == "HIT",
            fallback_count=state.fallback_count,
            status="ok" if result else "error",
            error_code=state.error.code if state.error else None,
        )
        self.tracker.record_nowait(event)
        logger.info(
            "request_completed",
            extra={
                "tier": state.tier,
                "model_used": event.model_used,
                "cache": state.cache_status,
                "fallback_count": event.fallback_count,
                "latency_ms": latency_ms,
                "cost_usd": str(cost),
                "status": event.status,
            },
        )
        return {"cost_usd": cost, "latency_ms": latency_ms}

    # ---- conditional edges -------------------------------------------------------------

    @staticmethod
    def after_cache(state: GatewayState) -> Literal["hit", "miss"]:
        return "hit" if state.cache_status == "HIT" else "miss"

    @staticmethod
    def after_call(state: GatewayState) -> Literal["success", "fatal", "retry_next", "exhausted"]:
        if state.completion is not None:
            return "success"
        if state.error is not None:
            return "fatal"
        if state.candidate_index < len(state.candidates):
            return "retry_next"
        return "exhausted"
