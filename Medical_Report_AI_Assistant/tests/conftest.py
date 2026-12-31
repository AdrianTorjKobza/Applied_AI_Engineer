"""Shared fixtures."""

from pathlib import Path

import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.llm.prompt_loader import PromptLoader
from app.rules.engine import CriticalValueRules
from tests.fakes import FakeLLM


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        checkpoint_db_path=":memory:",
        llm_retry_max_wait_s=0,
        llm_max_retries=3,
        log_level="WARNING",
        _env_file=None,  # type: ignore[call-arg]
    )


@pytest.fixture
def prompts() -> PromptLoader:
    return PromptLoader(PROJECT_ROOT / "prompts")


@pytest.fixture
def rules() -> CriticalValueRules:
    return CriticalValueRules.from_yaml(PROJECT_ROOT / "app" / "rules" / "critical_values.yaml")


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()
