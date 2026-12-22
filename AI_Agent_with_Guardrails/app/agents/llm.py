"""Factory for local Ollama chat models with structured (JSON-schema) output."""

from typing import Any

from langchain_ollama import ChatOllama

from app.core.config import Settings


def build_chat_model(settings: Settings, json_schema: dict[str, Any]) -> ChatOllama:
    """Deterministic Qwen 2.5 client constrained to ``json_schema``, with a timeout."""
    return ChatOllama(
        model=settings.ollama_model,
        base_url=settings.ollama_base_url,
        temperature=0,
        format=json_schema,
        client_kwargs={"timeout": settings.ollama_timeout_seconds},
    )
