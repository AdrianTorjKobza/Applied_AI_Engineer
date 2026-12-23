"""OpenAI-compatible chat completions endpoint."""

import time
from typing import Annotated, get_args

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse

from app.api.deps import ApiKeyDep, RequestIdDep, RuntimeDep
from app.api.errors import (
    GatewayTimeoutError,
    InvalidRequestError,
    UnknownModelError,
    UpstreamError,
)
from app.pipeline.service import GatewayTimeout
from app.pipeline.state import GatewayState
from app.schemas.common import CachePolicy
from app.schemas.openai import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    Choice,
    GatewayMeta,
    Usage,
)

router = APIRouter(prefix="/v1", tags=["chat"])

_POLICIES: tuple[str, ...] = get_args(CachePolicy)


def _parse_cache_policy(raw: str | None) -> CachePolicy:
    value = (raw or "default").lower()
    if value not in _POLICIES:
        raise InvalidRequestError(f"X-Cache-Policy must be one of {list(_POLICIES)}.")
    return value  # type: ignore[return-value]


def _to_response(state: GatewayState) -> ChatCompletionResponse:
    result = state.completion
    assert result is not None  # guaranteed by the caller
    return ChatCompletionResponse(
        id=f"chatcmpl-{state.request_id}",
        created=int(time.time()),
        model=result.model_used,
        choices=[
            Choice(
                message=ChatMessage(role="assistant", content=result.content),
                finish_reason=result.finish_reason,
            )
        ],
        usage=Usage(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.prompt_tokens + result.completion_tokens,
        ),
        gateway=GatewayMeta(
            request_id=state.request_id,
            tier=state.tier,
            route_reason=state.route_reason,
            model_used=result.model_used,
            provider=result.provider,
            cache=state.cache_status,
            fallback_count=state.fallback_count,
            attempts=state.attempts,
            latency_ms=state.latency_ms,
            cost_usd=state.cost_usd,
        ),
    )


def _gateway_headers(meta: GatewayMeta) -> dict[str, str]:
    route = f"{meta.tier or 'explicit'}; reason={meta.route_reason}"
    return {
        "X-Gateway-Route": route.encode("ascii", "replace").decode()[:200],
        "X-Gateway-Model": meta.model_used,
        "X-Cache": meta.cache,
        "X-Fallback-Count": str(meta.fallback_count),
        "X-Cost-USD": str(meta.cost_usd),
    }


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    body: ChatCompletionRequest,
    runtime: RuntimeDep,
    api_key_id: ApiKeyDep,
    request_id: RequestIdDep,
    x_cache_policy: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Route, cache, fall back and account for a chat completion."""
    if body.stream:
        raise InvalidRequestError("Streaming is not supported yet; set stream=false.")
    if not runtime.catalog.is_known_model(body.model):
        known = ["auto", *runtime.catalog.aliases, *runtime.catalog.models]
        raise UnknownModelError(f"Unknown model '{body.model}'.", details={"available": known})

    try:
        state = await runtime.gateway.run(
            body,
            request_id=request_id,
            api_key_id=api_key_id,
            cache_policy=_parse_cache_policy(x_cache_policy),
        )
    except GatewayTimeout as exc:
        raise GatewayTimeoutError("The gateway timed out waiting for a model.") from exc

    if state.completion is None:
        error = state.error
        attempts = [a.model_dump(exclude={"latency_ms"}) for a in state.attempts]
        if error is not None and error.code == "invalid_request":
            raise InvalidRequestError(error.message, details={"attempts": attempts})
        raise UpstreamError(
            error.message if error else "No model produced a response.",
            details={"attempts": attempts},
        )

    response = _to_response(state)
    return JSONResponse(
        content=response.model_dump(mode="json"), headers=_gateway_headers(response.gateway)
    )
