"""Pydantic v2 schemas for the API boundary and for structured LLM outputs."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from finance_coach.domain.enums import (
    AnomalyStatus,
    AnomalyType,
    Category,
    CategorySource,
)
from finance_coach.domain.periods import Period

DISCLAIMER = "Educational guidance generated from your own data. This is not regulated financial advice."


# ============================================================================================
# Transactions & import
# ============================================================================================
class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account: str
    booked_on: date
    amount: float
    currency: str
    raw_description: str
    merchant: str
    category: Category
    category_source: CategorySource
    confidence: float | None
    category_reason: str | None
    needs_review: bool


class TransactionPage(BaseModel):
    items: list[TransactionRead]
    total: int


class CategoryUpdate(BaseModel):
    category: Category
    apply_to_merchant: bool = Field(
        default=True, description="Create a merchant rule and re-categorize matching transactions."
    )


class CategoryUpdateResult(BaseModel):
    updated_transaction_ids: list[int]
    rule_created: bool


class CategorizationSummary(BaseModel):
    merchants_total: int = 0
    by_rule: int = 0
    by_cache: int = 0
    by_llm: int = 0
    needs_review: int = 0
    llm_calls: int = 0
    degraded: bool = False
    degraded_reason: str | None = None


class ImportResult(BaseModel):
    batch_id: int
    filename: str
    profile: str
    rows_read: int
    inserted: int
    duplicates_skipped: int
    periods: list[str]
    categorization: CategorizationSummary
    anomalies_new: int


class ImportBatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    profile: str
    rows_read: int
    inserted: int
    duplicates_skipped: int
    imported_at: datetime


class BankProfileInfo(BaseModel):
    name: str
    display_name: str


# ============================================================================================
# Anomalies
# ============================================================================================
class AnomalyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: AnomalyType
    severity: float
    period: str
    merchant: str | None
    category: Category | None
    transaction_ids: list[int]
    evidence: dict[str, Any]
    summary: str
    explanation: str | None
    suggested_action: str | None
    status: AnomalyStatus
    detected_at: datetime


class AnomalyStatusUpdate(BaseModel):
    status: AnomalyStatus


class ScanResult(BaseModel):
    periods: list[str]
    new: int
    updated: int


class ExplainResult(BaseModel):
    explained: int
    failed: int
    degraded_reason: str | None = None


# ============================================================================================
# Budgets & profile
# ============================================================================================
class BudgetItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: Category
    monthly_limit: float = Field(ge=0)


class ProfileData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    display_name: str = Field(default="You", max_length=80)
    monthly_income: float | None = Field(default=None, ge=0)
    savings_goal_pct: float = Field(default=20.0, ge=0, le=100)
    goals: str = Field(default="", max_length=1000)


# ============================================================================================
# Insights snapshot (deterministic metrics: the single source of numeric truth)
# ============================================================================================
class Metric(BaseModel):
    id: str
    label: str
    value: float
    unit: str


class CategoryBreakdown(BaseModel):
    category: Category
    spend: float
    transactions: int
    budget: float | None = None
    budget_used_pct: float | None = None
    projected: float
    avg_prev_3m: float | None = None
    change_vs_avg_pct: float | None = None


class MonthlyTrendPoint(BaseModel):
    period: str
    income: float
    spend: float
    savings_transfers: float


class RecurringItem(BaseModel):
    merchant: str
    category: Category
    last_amount: float
    last_date: date
    occurrences: int


class AnomalyBrief(BaseModel):
    id: int
    type: AnomalyType
    severity: float
    summary: str
    merchant: str | None
    category: Category | None


class FinancialSnapshot(BaseModel):
    period: str
    as_of: date
    currency: str
    is_partial_month: bool
    days_elapsed: int
    days_in_month: int
    metrics: list[Metric]
    categories: list[CategoryBreakdown]
    trend: list[MonthlyTrendPoint]
    recurring: list[RecurringItem]
    anomalies: list[AnomalyBrief]

    def metric_map(self) -> dict[str, Metric]:
        """Index metrics by id."""
        return {metric.id: metric for metric in self.metrics}


# ============================================================================================
# Structured LLM outputs (validated with Pydantic after Ollama's JSON-schema constrained decoding)
# ============================================================================================
class CategorizationItem(BaseModel):
    id: int = Field(description="The merchant id from the input table")
    category: Category
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(description="Very short justification")


class CategorizationBatch(BaseModel):
    items: list[CategorizationItem]


class AnomalyExplanation(BaseModel):
    explanation: str = Field(description="2-3 plain sentences explaining why this is unusual")
    suggested_action: str = Field(description="One short, concrete next step for the user")


class AdviceInsight(BaseModel):
    title: str
    detail: str
    metric_ids: list[str] = Field(min_length=1)
    priority: Literal["high", "medium", "low"]


class AdviceAction(BaseModel):
    action: str
    metric_ids: list[str] = Field(min_length=1)
    estimated_monthly_saving: float | None = Field(default=None, ge=0)


class LLMAdvice(BaseModel):
    summary: str
    insights: list[AdviceInsight] = Field(min_length=1)
    actions: list[AdviceAction] = Field(min_length=1)


class LLMChatAnswer(BaseModel):
    answer: str
    metric_ids: list[str]
    follow_ups: list[str] = Field(default_factory=list)


# ============================================================================================
# Coach API
# ============================================================================================
class ReviewRequest(BaseModel):
    period: Period | None = None


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    period: Period | None = None
    thread_id: str | None = Field(default=None, max_length=100)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class EvidencedInsight(BaseModel):
    title: str
    detail: str
    priority: Literal["high", "medium", "low"]
    evidence: list[Metric]


class EvidencedAction(BaseModel):
    action: str
    estimated_monthly_saving: float | None
    evidence: list[Metric]


class AdviceResponse(BaseModel):
    period: str
    summary: str
    insights: list[EvidencedInsight]
    actions: list[EvidencedAction]
    generated_by: str
    degraded: bool = False
    degraded_reason: str | None = None
    disclaimer: str = DISCLAIMER


class ChatResponse(BaseModel):
    thread_id: str
    period: str
    answer: str
    evidence: list[Metric]
    follow_ups: list[str]
    generated_by: str
    degraded: bool = False
    degraded_reason: str | None = None
    disclaimer: str = DISCLAIMER


class ChatHistory(BaseModel):
    thread_id: str
    turns: list[ChatTurn]


# ============================================================================================
# Health
# ============================================================================================
class LLMHealth(BaseModel):
    provider: str
    model: str
    available: bool
    model_installed: bool | None = None
    detail: str | None = None


class HealthStatus(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    llm: LLMHealth
