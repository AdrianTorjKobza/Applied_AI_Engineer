"""Application configuration loaded from environment variables / .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Runtime settings. Every value can be overridden with an environment variable."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"

    llm_num_ctx: int = Field(default=8192, ge=2048)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    llm_request_timeout_seconds: float = Field(default=180.0, gt=0)
    llm_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_backoff_base_seconds: float = Field(default=1.0, ge=0)
    llm_concurrency: int = Field(default=2, ge=1, le=16)

    grounding_max_retries: int = Field(default=1, ge=0, le=3)

    max_cvs_per_screening: int = Field(default=20, ge=1)
    max_upload_mb: float = Field(default=5.0, gt=0)

    data_dir: Path = PROJECT_ROOT / "data"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance (used as a FastAPI dependency)."""
    return Settings()
