"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime settings. Every field can be overridden with an ``MRA_``-prefixed env var."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="MRA_", extra="ignore")

    app_name: str = "Medical Report Assistant"
    log_level: str = "INFO"

    # --- Ollama / LLM -------------------------------------------------------
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_num_ctx: int = Field(8192, ge=1024)
    ollama_keep_alive: str = "10m"
    llm_temperature: float = Field(0.1, ge=0.0, le=1.0)
    llm_regeneration_temperature: float = Field(0.4, ge=0.0, le=1.0)
    llm_connect_timeout_s: float = Field(5.0, gt=0)
    llm_request_timeout_s: float = Field(300.0, gt=0)
    llm_max_retries: int = Field(3, ge=1)
    llm_retry_max_wait_s: float = Field(10.0, ge=0)
    llm_max_concurrency: int = Field(1, ge=1)

    # --- Workflow -------------------------------------------------------------
    context_budget_ratio: float = Field(0.7, gt=0.0, le=1.0)
    grounding_threshold: int = Field(85, ge=0, le=100)
    max_unsupported_ratio: float = Field(0.3, ge=0.0, le=1.0)
    max_extraction_attempts: int = Field(2, ge=1)
    max_findings: int = Field(15, ge=1)

    # --- Storage & files ------------------------------------------------------
    database_url: str = "sqlite+aiosqlite:///./data/mra.db"
    checkpoint_db_path: str = "./data/checkpoints.db"  # ":memory:" for ephemeral runs
    prompts_dir: Path = PROJECT_ROOT / "prompts"
    rules_path: Path = PROJECT_ROOT / "app" / "rules" / "critical_values.yaml"
    max_upload_mb: int = Field(10, ge=1)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance (one per process)."""
    return Settings()
