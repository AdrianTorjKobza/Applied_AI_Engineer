"""Cache key construction and cacheability rules."""

import hashlib
import json

from app.schemas.common import CachePolicy
from app.schemas.openai import ChatCompletionRequest

KEY_PREFIX = "llmgw:v1:"


def build_cache_key(request: ChatCompletionRequest) -> str:
    """SHA-256 over everything that can change the answer (whitespace-normalized)."""
    payload = {
        "model": request.model,
        "messages": [{"role": m.role, "content": m.content.strip()} for m in request.messages],
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
        "top_p": request.top_p,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return KEY_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_cacheable(request: ChatCompletionRequest, policy: CachePolicy) -> bool:
    """Only deterministic requests are cached by default; clients may force or bypass."""
    if policy == "bypass":
        return False
    if policy == "force":
        return True
    return request.temperature == 0
