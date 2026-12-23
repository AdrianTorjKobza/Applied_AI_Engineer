"""Models, usage, health and admin endpoints."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import ApiKeyDep, RuntimeDep
from app.schemas.usage import GroupBy, UsageEvent, UsageSummary

router = APIRouter()


class ChaosToggle(BaseModel):
    enabled: bool


@router.get("/v1/models", tags=["models"])
async def list_models(runtime: RuntimeDep, _: ApiKeyDep) -> dict[str, Any]:
    catalog = runtime.catalog
    data: list[dict[str, Any]] = [
        {"id": "auto", "object": "model", "owned_by": "gateway", "routes_to": "easy|hard"}
    ]
    data += [
        {"id": alias, "object": "model", "owned_by": "gateway", "routes_to": tier}
        for alias, tier in catalog.aliases.items()
    ]
    for name, spec in catalog.models.items():
        data.append(
            {
                "id": name,
                "object": "model",
                "owned_by": spec.provider,
                "description": spec.description,
                "tiers": [t for t, chain in catalog.tiers.items() if name in chain],
                "pricing_per_1m": {
                    "input": str(spec.input_per_1m),
                    "output": str(spec.output_per_1m),
                },
            }
        )
    return {"object": "list", "data": data, "tiers": catalog.tiers}


@router.get("/v1/usage", response_model=UsageSummary, tags=["usage"])
async def usage_summary(
    runtime: RuntimeDep,
    _: ApiKeyDep,
    start: datetime | None = None,
    end: datetime | None = None,
    group_by: GroupBy = "model",
) -> UsageSummary:
    """Cost/usage report. ``savings`` compares actual cost with sending everything to the
    baseline (hard-tier) model."""
    return await runtime.tracker.summary(start, end, group_by)


@router.get("/v1/usage/recent", response_model=list[UsageEvent], tags=["usage"])
async def usage_recent(
    runtime: RuntimeDep,
    _: ApiKeyDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> list[UsageEvent]:
    return await runtime.tracker.recent(limit)


@router.get("/health", tags=["ops"])
async def health(runtime: RuntimeDep) -> dict[str, Any]:
    providers = await runtime.registry.health()
    return {
        "status": "ok" if providers.get("ollama", False) else "degraded",
        "providers": providers,
        "circuits": runtime.breakers.snapshot(),
        "chaos_enabled": runtime.flags.chaos_enabled,
        "cache": {"backend": runtime.cache.name, "entries": await runtime.cache.size()},
        "router": runtime.settings.router_strategy,
    }


@router.get("/admin/chaos", tags=["admin"])
async def get_chaos(runtime: RuntimeDep, _: ApiKeyDep) -> ChaosToggle:
    return ChaosToggle(enabled=runtime.flags.chaos_enabled)


@router.post("/admin/chaos", tags=["admin"])
async def set_chaos(body: ChaosToggle, runtime: RuntimeDep, _: ApiKeyDep) -> ChaosToggle:
    """Prepend the flaky mock provider to every chain to demo fallback live."""
    runtime.flags.chaos_enabled = body.enabled
    return ChaosToggle(enabled=runtime.flags.chaos_enabled)


@router.delete("/admin/cache", tags=["admin"])
async def clear_cache(runtime: RuntimeDep, _: ApiKeyDep) -> dict[str, int]:
    return {"cleared": await runtime.cache.clear()}
