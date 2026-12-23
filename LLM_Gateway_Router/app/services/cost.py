"""Pricing, usage persistence and reporting."""

import asyncio
import logging
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.catalog import ModelCatalog
from app.db.models import UsageRecordORM
from app.schemas.usage import GroupBy, UsageEvent, UsageGroup, UsageSummary

logger = logging.getLogger(__name__)

NANO = Decimal("1e9")
MONEY_QUANT = Decimal("0.000000001")
ONE_MILLION = Decimal(1_000_000)


def money(value: Decimal) -> Decimal:
    """Quantize to 1e-9 USD; render zero as plain ``0`` instead of ``0E-9``."""
    return value.quantize(MONEY_QUANT) if value else Decimal("0")


class PricingTable:
    """Per-model prices from the catalog (USD per 1M tokens)."""

    def __init__(self, catalog: ModelCatalog) -> None:
        self._models = catalog.models

    def cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
        spec = self._models[model]
        total = (
            spec.input_per_1m * prompt_tokens + spec.output_per_1m * completion_tokens
        ) / ONE_MILLION
        return money(total)


def _to_nano(value: Decimal) -> int:
    return int((value * NANO).to_integral_value())


def _from_nano(value: int) -> Decimal:
    return money(Decimal(value) / NANO)


def _percentile(sorted_values: list[int], pct: float) -> int:
    """Nearest-rank percentile."""
    if not sorted_values:
        return 0
    rank = max(1, round(pct / 100 * len(sorted_values) + 0.4999))
    return sorted_values[min(rank, len(sorted_values)) - 1]


class CostTracker:
    """Persists usage events without blocking responses and builds reports."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._pending: set[asyncio.Task[None]] = set()

    def record_nowait(self, event: UsageEvent) -> None:
        """Schedule the write in the background; failures are logged, never raised."""
        task = asyncio.create_task(self._write(event))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def flush(self) -> None:
        """Wait for in-flight writes (used at shutdown and in tests)."""
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    async def _write(self, event: UsageEvent) -> None:
        data = event.model_dump(exclude={"cost_usd", "baseline_cost_usd"})
        row = UsageRecordORM(
            **data,
            cost_nano_usd=_to_nano(event.cost_usd),
            baseline_cost_nano_usd=_to_nano(event.baseline_cost_usd),
        )
        try:
            async with self._session_factory() as session:
                session.add(row)
                await session.commit()
        except SQLAlchemyError:
            logger.exception("usage_write_failed", extra={"usage_request_id": event.request_id})

    async def recent(self, limit: int = 20) -> list[UsageEvent]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(UsageRecordORM)
                .order_by(UsageRecordORM.created_at.desc(), UsageRecordORM.id.desc())
                .limit(limit)
            )
            return [self._to_event(r) for r in rows]

    async def summary(
        self, start: datetime | None, end: datetime | None, group_by: GroupBy
    ) -> UsageSummary:
        """Aggregate in Python: simple and fine for a local demo (push to SQL at scale)."""
        stmt = select(UsageRecordORM)
        if start is not None:
            stmt = stmt.where(UsageRecordORM.created_at >= start)
        if end is not None:
            stmt = stmt.where(UsageRecordORM.created_at < end)
        async with self._session_factory() as session:
            rows = list(await session.scalars(stmt))

        total = len(rows)
        cost = sum(r.cost_nano_usd for r in rows)
        baseline = sum(r.baseline_cost_nano_usd for r in rows)
        errors = sum(1 for r in rows if r.status == "error")
        latencies = sorted(r.latency_ms for r in rows)

        groups: dict[str, list[UsageRecordORM]] = defaultdict(list)
        if group_by != "none":
            for row in rows:
                key = {
                    "model": row.model_used,
                    "tier": row.tier,
                    "api_key": row.api_key_id,
                }[group_by]
                groups[key or "n/a"].append(row)

        def rate(count: int) -> float:
            return round(count / total, 4) if total else 0.0

        return UsageSummary(
            start=start,
            end=end,
            total_requests=total,
            errors=errors,
            prompt_tokens=sum(r.prompt_tokens for r in rows),
            completion_tokens=sum(r.completion_tokens for r in rows),
            total_cost_usd=_from_nano(cost),
            baseline_cost_usd=_from_nano(baseline),
            savings_usd=_from_nano(baseline - cost),
            savings_pct=round((baseline - cost) / baseline * 100, 2) if baseline else 0.0,
            cache_hit_rate=rate(sum(1 for r in rows if r.cache_hit)),
            fallback_rate=rate(sum(1 for r in rows if r.fallback_count > 0)),
            error_rate=rate(errors),
            latency_p50_ms=_percentile(latencies, 50),
            latency_p95_ms=_percentile(latencies, 95),
            group_by=group_by,
            groups=[
                UsageGroup(
                    key=key,
                    requests=len(items),
                    prompt_tokens=sum(r.prompt_tokens for r in items),
                    completion_tokens=sum(r.completion_tokens for r in items),
                    cost_usd=_from_nano(sum(r.cost_nano_usd for r in items)),
                )
                for key, items in sorted(groups.items())
            ],
        )

    @staticmethod
    def _to_event(row: UsageRecordORM) -> UsageEvent:
        return UsageEvent.model_validate(
            {
                "request_id": row.request_id,
                # SQLite drops tzinfo; values are always written in UTC.
                "created_at": row.created_at.replace(tzinfo=row.created_at.tzinfo or UTC),
                "api_key_id": row.api_key_id,
                "tier": row.tier,
                "route_reason": row.route_reason,
                "model_requested": row.model_requested,
                "model_used": row.model_used,
                "provider": row.provider,
                "prompt_tokens": row.prompt_tokens,
                "completion_tokens": row.completion_tokens,
                "cost_usd": _from_nano(row.cost_nano_usd),
                "baseline_cost_usd": _from_nano(row.baseline_cost_nano_usd),
                "latency_ms": row.latency_ms,
                "cache_hit": row.cache_hit,
                "fallback_count": row.fallback_count,
                "status": row.status,
                "error_code": row.error_code,
            }
        )
