"""Shared fixtures. No test needs Ollama: LLM behaviour is scripted with FakeProvider."""

from collections.abc import Callable, Iterator
from datetime import date
from itertools import count
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from finance_coach.core.config import Settings
from finance_coach.domain.enums import Category
from finance_coach.domain.views import TxnView
from finance_coach.llm.base import LLMProvider
from finance_coach.llm.fake_provider import FakeProvider, offline_stub_handler
from finance_coach.main import create_app

ROOT = Path(__file__).resolve().parent.parent
AS_OF = date(2026, 12, 28)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        bank_profiles_dir=ROOT / "bank_profiles",
        demo_data_dir=ROOT / "data" / "demo",
        llm_provider="offline",
        as_of_date=AS_OF,
        log_level="WARNING",
        llm_max_attempts=1,
    )


@pytest.fixture
def make_client(settings: Settings) -> Iterator[Callable[[LLMProvider | None], TestClient]]:
    clients: list[TestClient] = []

    def _make(llm: LLMProvider | None = None) -> TestClient:
        client = TestClient(create_app(settings, llm or FakeProvider(offline_stub_handler)))
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def txn_factory() -> Callable[..., TxnView]:
    ids = count(1)

    def _make(day: date, amount: float, merchant: str, category: Category = Category.SHOPPING) -> TxnView:
        return TxnView(id=next(ids), booked_on=day, amount=amount, merchant=merchant, category=category)

    return _make
