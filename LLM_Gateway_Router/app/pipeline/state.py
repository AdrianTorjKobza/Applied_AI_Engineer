"""LangGraph state for one gateway request."""

from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import CachePolicy, CacheStatus, Tier
from app.schemas.gateway import AttemptRecord, CompletionResult, GatewayErrorInfo
from app.schemas.openai import ChatCompletionRequest


class GatewayState(BaseModel):
    # Inputs
    request_id: str
    api_key_id: str
    request: ChatCompletionRequest
    cache_policy: CachePolicy = "default"
    started_at: float

    # Cache
    cache_key: str | None = None
    cache_status: CacheStatus = "BYPASS"

    # Routing
    tier: Tier | None = None
    route_reason: str = ""
    candidates: list[str] = Field(default_factory=list)
    candidate_index: int = 0

    # Execution
    attempts: list[AttemptRecord] = Field(default_factory=list)
    completion: CompletionResult | None = None
    error: GatewayErrorInfo | None = None

    # Accounting
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0

    @property
    def fallback_count(self) -> int:
        """Candidates tried beyond the first one."""
        return max(0, len(self.attempts) - 1)
