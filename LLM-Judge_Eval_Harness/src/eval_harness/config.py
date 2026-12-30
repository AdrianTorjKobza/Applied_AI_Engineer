"""Application settings loaded from environment variables (prefix ``EVAL_``) or ``.env``."""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Harness configuration.

    Every field can be overridden with an ``EVAL_<FIELD_NAME>`` environment variable.
    """

    model_config = SettingsConfigDict(
        env_prefix="EVAL_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Ollama and models
    ollama_base_url: str = "http://localhost:11434"
    sut_model: str = "qwen2.5:7b"
    judge_model: str = "qwen2.5:7b"  # swappable later to reduce self-grading bias

    # Inference options, kept deterministic for reproducible runs
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    seed: int = 42
    num_ctx: int = Field(4096, ge=512)

    # Reliability
    connect_timeout_s: float = Field(5.0, gt=0)
    request_timeout_s: float = Field(180.0, gt=0)
    max_retries: int = Field(3, ge=1, description="Total attempts per Ollama request")
    retry_backoff_s: float = Field(1.0, ge=0)
    retry_max_wait_s: float = Field(20.0, ge=0)
    max_concurrent_requests: int = Field(2, ge=1, description="Keep <= OLLAMA_NUM_PARALLEL")

    # Dataset and judge
    expected_case_count: int = Field(10, ge=1)
    judge_votes: int = Field(3, ge=1)

    # Regression gate
    min_pass_rate: float = Field(0.90, ge=0.0, le=1.0)
    max_regressed_cases: int = Field(0, ge=0)
    max_mean_score_drop: float = Field(0.05, ge=0.0, le=1.0)

    # Paths
    dataset_path: Path = Path("golden/cases.yaml")
    baseline_path: Path = Path("baselines/main.json")
    prompts_dir: Path = Path("prompts")
    reports_dir: Path = Path("reports")
    history_db_path: Path = Path(".eval/history.db")

    @field_validator("judge_votes")
    @classmethod
    def _odd_votes(cls, value: int) -> int:
        # An odd number of votes guarantees a strict majority.
        if value % 2 == 0:
            raise ValueError("judge_votes must be odd (1, 3, 5, ...)")
        return value
