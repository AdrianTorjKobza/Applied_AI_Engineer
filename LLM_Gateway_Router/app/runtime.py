"""Composition root: builds and tears down every long-lived dependency."""

from collections.abc import Mapping
from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.core.catalog import ModelCatalog, load_catalog
from app.db.session import create_engine, create_session_factory, init_db
from app.pipeline.graph import build_gateway_graph
from app.pipeline.nodes import GatewayNodes, RuntimeFlags
from app.pipeline.service import GatewayService
from app.providers.base import LLMProvider
from app.providers.mock_cloud import MockCloudProvider
from app.providers.mock_flaky import MockFlakyProvider
from app.providers.ollama import OllamaProvider
from app.providers.registry import ProviderRegistry
from app.services.cache.base import CacheBackend
from app.services.cache.factory import create_cache
from app.services.circuit_breaker import BreakerRegistry
from app.services.cost import CostTracker, PricingTable
from app.services.fallback import FallbackExecutor, RetryPolicy
from app.services.router.base import ComplexityClassifier
from app.services.router.heuristic import HeuristicClassifier
from app.services.router.llm_judge import LLMJudgeClassifier


@dataclass
class GatewayRuntime:
    settings: Settings
    catalog: ModelCatalog
    registry: ProviderRegistry
    cache: CacheBackend
    breakers: BreakerRegistry
    tracker: CostTracker
    flags: RuntimeFlags
    gateway: GatewayService
    http_client: httpx.AsyncClient
    engine: AsyncEngine

    async def aclose(self) -> None:
        await self.tracker.flush()
        await self.cache.close()
        await self.http_client.aclose()
        await self.engine.dispose()


async def build_runtime(
    settings: Settings, provider_overrides: Mapping[str, LLMProvider] | None = None
) -> GatewayRuntime:
    """Wire everything together. ``provider_overrides`` lets tests inject fakes."""
    catalog = load_catalog(settings.models_config_path)
    http_client = httpx.AsyncClient(
        base_url=settings.ollama_base_url,
        timeout=httpx.Timeout(
            settings.request_timeout_seconds, connect=settings.connect_timeout_seconds
        ),
    )
    providers: dict[str, LLMProvider] = {
        "ollama": OllamaProvider(http_client),
        "mock_cloud": MockCloudProvider(latency_ms=settings.mock_cloud_latency_ms),
        "mock_flaky": MockFlakyProvider(settings.chaos_failure_rate, settings.chaos_latency_ms),
    }
    providers.update(provider_overrides or {})
    registry = ProviderRegistry(catalog, providers)

    breakers = BreakerRegistry(settings.circuit_failure_threshold, settings.circuit_reset_seconds)
    executor = FallbackExecutor(
        registry,
        breakers,
        RetryPolicy(
            max_retries=settings.max_retries,
            backoff_base_seconds=settings.backoff_base_seconds,
            backoff_max_seconds=settings.backoff_max_seconds,
        ),
    )

    heuristic = HeuristicClassifier(threshold=settings.router_threshold)
    classifier: ComplexityClassifier = heuristic
    if settings.router_strategy == "llm_judge":
        classifier = LLMJudgeClassifier(
            provider=providers["ollama"],
            model=settings.judge_model,
            timeout_seconds=settings.judge_timeout_seconds,
            fallback=heuristic,
        )

    engine = create_engine(settings.database_url)
    await init_db(engine)
    tracker = CostTracker(create_session_factory(engine))
    cache = create_cache(settings)
    flags = RuntimeFlags(chaos_enabled=settings.chaos_mode)

    nodes = GatewayNodes(
        catalog=catalog,
        cache=cache,
        cache_ttl_seconds=settings.cache_ttl_seconds,
        classifier=classifier,
        executor=executor,
        pricing=PricingTable(catalog),
        tracker=tracker,
        flags=flags,
    )
    gateway = GatewayService(build_gateway_graph(nodes), settings.gateway_timeout_seconds)

    return GatewayRuntime(
        settings=settings,
        catalog=catalog,
        registry=registry,
        cache=cache,
        breakers=breakers,
        tracker=tracker,
        flags=flags,
        gateway=gateway,
        http_client=http_client,
        engine=engine,
    )
