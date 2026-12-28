"""Application configuration loaded from environment variables (prefix ``FC_``) or a ``.env`` file."""

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings.

    Every value can be overridden with an environment variable, e.g. ``FC_OLLAMA_MODEL=qwen2.5:7b``.
    """

    model_config = SettingsConfigDict(env_file=".env", env_prefix="FC_", extra="ignore")

    # --- Application -------------------------------------------------------------------------
    app_name: str = "Personal Finance AI Coach"
    log_level: str = "INFO"
    base_currency: str = "AED"
    country: str = "United Arab Emirates"
    database_url: str = "sqlite+aiosqlite:///./data/finance_coach.db"
    checkpoint_db_path: Path = Path("data/checkpoints.db")
    bank_profiles_dir: Path = Path("bank_profiles")
    demo_data_dir: Path = Path("data/demo")
    enable_demo_endpoints: bool = True
    # Freezes "today" for reproducible demos and tests. ``None`` means the real current date.
    as_of_date: date | None = None

    # --- LLM ---------------------------------------------------------------------------------
    llm_provider: Literal["ollama", "offline"] = "ollama"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_num_ctx: int = Field(default=8192, ge=2048)
    ollama_keep_alive: str = "10m"
    llm_connect_timeout_s: float = Field(default=5.0, gt=0)
    llm_request_timeout_s: float = Field(default=180.0, gt=0)
    llm_max_attempts: int = Field(default=3, ge=1, le=6)
    categorizer_temperature: float = Field(default=0.0, ge=0, le=1)
    coach_temperature: float = Field(default=0.3, ge=0, le=1)

    # --- Categorization ----------------------------------------------------------------------
    categorize_batch_size: int = Field(default=20, ge=1, le=100)
    categorize_confidence_threshold: float = Field(default=0.7, ge=0, le=1)
    graph_max_repair_attempts: int = Field(default=2, ge=0, le=5)

    # --- Anomaly detection -------------------------------------------------------------------
    anomaly_min_history: int = Field(default=5, ge=3)
    anomaly_zscore_threshold: float = Field(default=3.5, gt=0)
    anomaly_min_abs_deviation: float = Field(default=50.0, ge=0)
    duplicate_window_days: int = Field(default=2, ge=0)
    duplicate_min_amount: float = Field(default=100.0, ge=0)
    new_merchant_high_amount: float = Field(default=1000.0, ge=0)
    new_merchant_min_history_days: int = Field(default=60, ge=0)
    category_spike_ratio: float = Field(default=1.5, gt=1)
    category_spike_min_increase: float = Field(default=200.0, ge=0)
    category_spike_min_days_elapsed: int = Field(default=7, ge=1)
    subscription_change_min_pct: float = Field(default=5.0, gt=0)

    def today(self) -> date:
        """Return the effective 'today' (frozen ``as_of_date`` when configured)."""
        return self.as_of_date or date.today()


@lru_cache
def get_settings() -> Settings:
    """Return a cached settings instance."""
    return Settings()
