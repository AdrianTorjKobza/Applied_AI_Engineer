from datetime import date

from finance_coach.domain.enums import Category
from finance_coach.domain.schemas import ProfileData
from finance_coach.services.metrics import build_snapshot


def test_snapshot_metrics_and_fixed_cost_projection(txn_factory) -> None:
    txns = []
    for m in (9, 10, 11, 12):
        txns.append(txn_factory(date(2026, m, 1), -8500, "rent payment", Category.HOUSING))
        txns.append(txn_factory(date(2026, m, 1), 28000, "salary transfer", Category.INCOME))
        txns.append(txn_factory(date(2026, m, 3), -600, "talabat", Category.DINING))
    snap = build_snapshot(
        txns,
        period="2026-12",
        today=date(2026, 12, 10),
        currency="AED",
        budgets={Category.DINING: 1000},
        profile=ProfileData(),
        anomalies=[],
    )
    metrics = snap.metric_map()
    assert snap.is_partial_month and snap.days_elapsed == 10
    # Rent is a fixed cost: it must not be projected linearly (8500 * 31 / 10).
    assert metrics["projected_housing"].value == 8500
    assert metrics["projected_dining"].value == round(600 * 31 / 10, 2)
    assert metrics["over_budget_dining"].value == round(600 * 31 / 10 - 1000, 2)
    assert "cut20_saving_dining" in metrics
    assert metrics["total_income"].value == 28000
