"""Usage and cost reporting models."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import Tier

GroupBy = Literal["model", "tier", "api_key", "none"]


class UsageEvent(BaseModel):
    """One gateway request as persisted in ``usage_records``."""

    request_id: str
    created_at: datetime
    api_key_id: str
    tier: Tier | None
    route_reason: str
    model_requested: str
    model_used: str | None
    provider: str | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    baseline_cost_usd: Decimal
    latency_ms: int
    cache_hit: bool
    fallback_count: int
    status: Literal["ok", "error"]
    error_code: str | None = None


class UsageGroup(BaseModel):
    key: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal


class UsageSummary(BaseModel):
    start: datetime | None
    end: datetime | None
    total_requests: int
    errors: int
    prompt_tokens: int
    completion_tokens: int
    total_cost_usd: Decimal
    baseline_cost_usd: Decimal
    savings_usd: Decimal
    savings_pct: float
    cache_hit_rate: float
    fallback_rate: float
    error_rate: float
    latency_p50_ms: int
    latency_p95_ms: int
    group_by: GroupBy
    groups: list[UsageGroup]
