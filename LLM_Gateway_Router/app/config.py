"""Application settings loaded from environment variables (prefix ``GATEWAY_``)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the gateway.

    Every field can be overridden with an environment variable, e.g.
    ``GATEWAY_OLLAMA_BASE_URL=http://host.docker.internal:11434``.
    """

    model_config = SettingsConfigDict(env_prefix="GATEWAY_", env_file=".env", extra="ignore")

    app_name: str = "LLM Gateway"
    log_level: str = "INFO"

    # Auth
    auth_enabled: bool = True
    api_keys: str = Field(
        default="dev-key-123", description="Comma-separated list of accepted API keys."
    )

    # Catalog / backends
    models_config_path: Path = Path("config/models.yaml")
    ollama_base_url: str = "http://localhost:11434"
    database_url: str = "sqlite+aiosqlite:///./data/gateway.db"

    # Timeouts (seconds)
    connect_timeout_seconds: float = Field(default=2.0, gt=0)
    request_timeout_seconds: float = Field(default=60.0, gt=0)
    gateway_timeout_seconds: float = Field(default=120.0, gt=0)

    # Retries / circuit breaker
    max_retries: int = Field(default=2, ge=0, le=5)
    backoff_base_seconds: float = Field(default=0.25, ge=0)
    backoff_max_seconds: float = Field(default=4.0, ge=0)
    circuit_failure_threshold: int = Field(default=5, ge=1)
    circuit_reset_seconds: float = Field(default=30.0, gt=0)

    # Router
    router_strategy: Literal["heuristic", "llm_judge"] = "heuristic"
    router_threshold: float = Field(default=0.4, ge=0, le=1)
    judge_model: str = "qwen2.5:0.5b"
    judge_timeout_seconds: float = Field(default=5.0, gt=0)

    # Cache
    cache_backend: Literal["memory", "redis"] = "memory"
    cache_ttl_seconds: int = Field(default=3600, ge=1)
    cache_max_entries: int = Field(default=1000, ge=1)
    redis_url: str = "redis://localhost:6379/0"

    # Mock providers / chaos
    chaos_mode: bool = False
    chaos_failure_rate: float = Field(default=0.7, ge=0, le=1)
    chaos_latency_ms: int = Field(default=300, ge=0)
    mock_cloud_latency_ms: int = Field(default=150, ge=0)

    @property
    def api_key_set(self) -> frozenset[str]:
        """Accepted API keys as a set (empty entries ignored)."""
        return frozenset(key.strip() for key in self.api_keys.split(",") if key.strip())


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
