"""SQLModel persistence models (single-user, SQLite)."""

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel

from finance_coach.domain.enums import (
    AnomalyStatus,
    AnomalyType,
    Category,
    CategorySource,
    RuleSource,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ImportBatch(SQLModel, table=True):
    """One uploaded statement file."""

    id: int | None = Field(default=None, primary_key=True)
    filename: str
    profile: str
    rows_read: int = 0
    inserted: int = 0
    duplicates_skipped: int = 0
    imported_at: datetime = Field(default_factory=_utcnow)


class Transaction(SQLModel, table=True):
    """A single bank transaction. Negative ``amount`` = money out."""

    id: int | None = Field(default=None, primary_key=True)
    import_batch_id: int | None = Field(default=None, foreign_key="importbatch.id", index=True)
    account: str = "main"
    booked_on: date = Field(index=True)
    amount: float
    currency: str = "AED"
    raw_description: str
    merchant: str = Field(index=True)
    category: Category = Field(default=Category.OTHER, index=True)
    category_source: CategorySource = Field(default=CategorySource.PENDING, index=True)
    confidence: float | None = None
    category_reason: str | None = None
    needs_review: bool = Field(default=False, index=True)
    dedup_hash: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=_utcnow)


class MerchantRule(SQLModel, table=True):
    """Maps a normalized merchant (exact or prefix) to a category. Also acts as the LLM cache."""

    id: int | None = Field(default=None, primary_key=True)
    merchant_pattern: str = Field(unique=True, index=True)
    category: Category
    source: RuleSource
    created_at: datetime = Field(default_factory=_utcnow)


class Budget(SQLModel, table=True):
    """Standing monthly budget per category (single user)."""

    id: int | None = Field(default=None, primary_key=True)
    category: Category = Field(unique=True, index=True)
    monthly_limit: float


class Anomaly(SQLModel, table=True):
    """A deterministic anomaly finding, optionally explained by the LLM."""

    id: int | None = Field(default=None, primary_key=True)
    fingerprint: str = Field(unique=True, index=True)
    type: AnomalyType = Field(index=True)
    severity: float
    period: str = Field(index=True)
    merchant: str | None = None
    category: Category | None = None
    transaction_ids: list[int] = Field(default_factory=list, sa_column=Column(JSON))
    evidence: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    summary: str
    explanation: str | None = None
    suggested_action: str | None = None
    status: AnomalyStatus = Field(default=AnomalyStatus.NEW, index=True)
    detected_at: datetime = Field(default_factory=_utcnow)


class UserProfile(SQLModel, table=True):
    """Single-user profile used to personalise advice."""

    id: int | None = Field(default=1, primary_key=True)
    display_name: str = "You"
    monthly_income: float | None = None
    savings_goal_pct: float = 20.0
    goals: str = ""
