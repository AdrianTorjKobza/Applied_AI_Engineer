from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.core.catalog import load_catalog
from app.db.session import create_engine, create_session_factory, init_db
from app.schemas.usage import UsageEvent
from app.services.cost import CostTracker, PricingTable, _percentile

CATALOG = load_catalog(Path(__file__).resolve().parents[2] / "config" / "models.yaml")


def test_pricing_math() -> None:
    pricing = PricingTable(CATALOG)
    # qwen2.5:7b: 0.50 in / 1.50 out per 1M tokens
    assert pricing.cost("qwen2.5:7b", 1_000_000, 0) == Decimal("0.5")
    assert pricing.cost("qwen2.5:7b", 1000, 2000) == Decimal("0.0035")
    assert pricing.cost("qwen2.5:1.5b", 0, 0) == Decimal("0")


def test_percentile_nearest_rank() -> None:
    assert _percentile([], 95) == 0
    assert _percentile([10, 20, 30, 40], 50) == 20
    assert _percentile(list(range(1, 101)), 95) == 95


def event(**kw: object) -> UsageEvent:
    base: dict[str, object] = {
        "request_id": "r",
        "created_at": datetime.now(UTC),
        "api_key_id": "k",
        "tier": "easy",
        "route_reason": "test",
        "model_requested": "auto",
        "model_used": "qwen2.5:1.5b",
        "provider": "ollama",
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "cost_usd": Decimal("0.00002"),
        "baseline_cost_usd": Decimal("0.000125"),
        "latency_ms": 100,
        "cache_hit": False,
        "fallback_count": 0,
        "status": "ok",
    }
    base.update(kw)
    return UsageEvent.model_validate(base)


async def test_tracker_summary_and_savings(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite+aiosqlite:///{tmp_path / 'u.db'}")
    await init_db(engine)
    tracker = CostTracker(create_session_factory(engine))
    tracker.record_nowait(event())
    tracker.record_nowait(event(cache_hit=True, cost_usd=Decimal("0"), latency_ms=2))
    tracker.record_nowait(
        event(
            model_used="mock-premium",
            fallback_count=1,
            latency_ms=300,
            cost_usd=Decimal("0.001"),
            tier="hard",
        )
    )
    tracker.record_nowait(
        event(
            status="error",
            model_used=None,
            cost_usd=Decimal("0"),
            baseline_cost_usd=Decimal("0"),
            error_code="all_providers_failed",
        )
    )
    await tracker.flush()

    s = await tracker.summary(None, None, "model")
    assert s.total_requests == 4 and s.errors == 1
    assert s.total_cost_usd == Decimal("0.00102")
    assert s.baseline_cost_usd == Decimal("0.000375")
    assert s.savings_usd == Decimal("-0.000645")  # premium fallback made this run pricier
    assert s.cache_hit_rate == 0.25 and s.fallback_rate == 0.25
    assert {g.key for g in s.groups} == {"qwen2.5:1.5b", "mock-premium", "n/a"}

    future = await tracker.summary(datetime.now(UTC) + timedelta(hours=1), None, "none")
    assert future.total_requests == 0 and future.groups == []

    recent = await tracker.recent(10)
    assert len(recent) == 4 and {r.status for r in recent} == {"ok", "error"}
    assert all(r.created_at.tzinfo is not None for r in recent)
    assert str(recent[0].cost_usd) in {"0", "0.000020000", "0.001000000"}
    await engine.dispose()
