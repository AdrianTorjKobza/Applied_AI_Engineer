"""Internal domain models shared by services, pipeline and API."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import FinishReason, Tier


class RouteDecision(BaseModel):
    """Output of a complexity classifier."""

    tier: Tier
    score: float | None = None
    reasons: list[str] = Field(default_factory=list)
    strategy: str

    @property
    def reason_text(self) -> str:
        """Compact human-readable reason, e.g. ``heuristic(0.60): keyword:design,code_block``."""
        score = f"({self.score:.2f})" if self.score is not None else ""
        reasons = ",".join(self.reasons) if self.reasons else "default"
        return f"{self.strategy}{score}: {reasons}"


class AttemptRecord(BaseModel):
    """One candidate model tried by the fallback executor."""

    model: str
    provider: str
    status: Literal["success", "failed", "skipped"]
    error_type: str | None = None
    tries: int = 0
    latency_ms: int = 0


class CompletionResult(BaseModel):
    """Normalized result of a successful provider call."""

    content: str
    model_used: str
    provider: str
    finish_reason: FinishReason = "stop"
    prompt_tokens: int
    completion_tokens: int


class CachedEntry(BaseModel):
    """What the response cache stores."""

    result: CompletionResult
    tier: Tier | None
    route_reason: str


class GatewayErrorInfo(BaseModel):
    """Serializable error carried in the pipeline state."""

    code: str
    status_code: int
    message: str
