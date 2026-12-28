"""Builds the configured LLM provider."""

from finance_coach.core.config import Settings
from finance_coach.llm.base import LLMProvider
from finance_coach.llm.fake_provider import FakeProvider, offline_stub_handler
from finance_coach.llm.ollama_provider import OllamaProvider


def create_provider(settings: Settings) -> LLMProvider:
    """Return the provider selected by ``FC_LLM_PROVIDER``."""
    if settings.llm_provider == "offline":
        return FakeProvider(offline_stub_handler, model_name="offline-stub")
    return OllamaProvider(settings)
