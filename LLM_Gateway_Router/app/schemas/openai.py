"""OpenAI-compatible request/response models (subset used by the gateway)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import CacheStatus, FinishReason, Tier
from app.schemas.gateway import AttemptRecord


class ChatMessage(BaseModel):
    """A single chat message (text content only)."""

    role: Literal["system", "user", "assistant"]
    content: str


class ChatCompletionRequest(BaseModel):
    """Subset of the OpenAI chat-completions request.

    Unknown OpenAI parameters are accepted and ignored so that existing SDKs work unchanged.
    """

    model_config = ConfigDict(extra="ignore")

    model: str = Field(default="auto", description="'auto', an alias ('fast'/'smart') or a model.")
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = Field(default=1.0, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=8192)
    top_p: float | None = Field(default=None, ge=0, le=1)
    stream: bool = False
    user: str | None = None


class Choice(BaseModel):
    index: int = 0
    message: ChatMessage
    finish_reason: FinishReason = "stop"


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class GatewayMeta(BaseModel):
    """Gateway-specific metadata (extra field; OpenAI SDKs ignore it)."""

    request_id: str
    tier: Tier | None
    route_reason: str
    model_used: str
    provider: str
    cache: CacheStatus
    fallback_count: int
    attempts: list[AttemptRecord]
    latency_ms: int
    cost_usd: Decimal


class ChatCompletionResponse(BaseModel):
    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int
    model: str
    choices: list[Choice]
    usage: Usage
    gateway: GatewayMeta
