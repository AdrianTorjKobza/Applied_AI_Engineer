"""Application settings loaded from environment variables or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every tunable value lives here; no other module hardcodes configuration."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Local LLM
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_seconds: float = Field(default=60.0, gt=0)

    # API
    api_key: str = "local-demo-key"
    rate_limit_per_minute: int = Field(default=30, ge=1)

    # Persistence
    database_url: str = "sqlite:///./data/agent.db"
    sqlite_checkpoint_path: str = "./data/checkpoints.sqlite"

    # Agent
    workspace: str = "./workspace"
    sample_workspace: str = "./sample_data/workspace"
    outbox_dir: str = "./data/outbox"
    max_agent_steps: int = Field(default=10, ge=1, le=50)
    tool_timeout_seconds: float = Field(default=15.0, gt=0)
    approval_ttl_seconds: int = Field(default=600, ge=10)
    max_tool_result_chars: int = Field(default=4000, ge=200)

    # Guardrails
    input_classifier_enabled: bool = True
    classifier_threshold: float = Field(default=0.7, ge=0, le=1)
    allowed_email_domains: str = "example.com"

    @property
    def email_domains(self) -> frozenset[str]:
        """Comma-separated ``ALLOWED_EMAIL_DOMAINS`` as a normalized set."""
        return frozenset(d.strip().lower() for d in self.allowed_email_domains.split(",") if d.strip())

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def ensure_local_dirs(self) -> None:
        """Create folders for SQLite files and the workspace."""
        Path(self.workspace).mkdir(parents=True, exist_ok=True)
        Path(self.outbox_dir).mkdir(parents=True, exist_ok=True)
        if self.is_sqlite:
            Path(self.sqlite_checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
            db_path = self.database_url.split("///", 1)[-1]
            if db_path and db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Cached settings (``.env`` is read once per process)."""
    return Settings()
