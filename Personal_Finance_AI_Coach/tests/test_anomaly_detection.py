from datetime import date, timedelta

from finance_coach.domain.enums import AnomalyType, Category
from finance_coach.services.anomaly_detection import (
    DetectorConfig,
    detect_amount_outliers,
    detect_category_spikes,
    detect_duplicate_charges,
    detect_new_merchant_high_amount,
    detect_subscription_changes,
)

CFG = DetectorConfig()
DEC = "2026-12"


def test_amount_outlier_flags_large_basket(txn_factory) -> None:
    txns = [txn_factory(date(2026, 11, d), -300 - d, "carrefour", Category.GROCERIES) for d in range(1, 15)]
    txns.append(txn_factory(date(2026, 12, 13), -1486.5, "carrefour", Category.GROCERIES))
    found = detect_amount_outliers(txns, DEC, CFG)
    assert [a.type for a in found] == [AnomalyType.AMOUNT_OUTLIER]
    assert found[0].evidence["times_usual"] > 4


def test_amount_outlier_ignores_normal_variation(txn_factory) -> None:
    txns = [txn_factory(date(2026, 12, d), -(50 + d * 3), "talabat", Category.DINING) for d in range(1, 25)]
    assert detect_amount_outliers(txns, DEC, CFG) == []


def test_duplicate_charge_detected_but_habitual_repeats_ignored(txn_factory) -> None:
    dup = [txn_factory(date(2026, 12, 19), -289, "amazon order"), txn_factory(date(2026, 12, 20), -289, "amazon order")]
    assert len(detect_duplicate_charges(dup, DEC, CFG)) == 1

    salik = [
        txn_factory(date(2026, 9, 1) + timedelta(days=7 * i), -100, "salik topup", Category.TRANSPORT)
        for i in range(16)
    ]
    salik.append(txn_factory(salik[-1].booked_on + timedelta(days=1), -100, "salik topup", Category.TRANSPORT))
    assert detect_duplicate_charges(salik, DEC, CFG) == []


def test_new_merchant_requires_history(txn_factory) -> None:
    history = [txn_factory(date(2026, 7, 1), -50, "talabat", Category.DINING)]
    big = txn_factory(date(2026, 12, 21), -4850, "luxe timepieces")
    assert len(detect_new_merchant_high_amount([*history, big], DEC, CFG)) == 1
    early = txn_factory(date(2026, 7, 10), -4850, "luxe timepieces")
    assert detect_new_merchant_high_amount([*history, early], "2026-07", CFG) == []


def test_category_spike_uses_projection(txn_factory) -> None:
    txns = [txn_factory(date(2026, m, 10), -1000, "talabat", Category.DINING) for m in (9, 10, 11)]
    txns += [txn_factory(date(2026, 12, d), -300, "talabat", Category.DINING) for d in (2, 5, 8, 10)]
    found = detect_category_spikes(txns, DEC, date(2026, 12, 10), CFG)
    assert len(found) == 1 and found[0].evidence["projected_month_end"] > 3000


def test_subscription_price_change_but_not_variable_bills(txn_factory) -> None:
    netflix = [txn_factory(date(2026, m, 5), -49, "netflix", Category.SUBSCRIPTIONS) for m in range(7, 12)]
    netflix.append(txn_factory(date(2026, 12, 5), -63, "netflix", Category.SUBSCRIPTIONS))
    found = detect_subscription_changes(netflix, DEC, CFG)
    assert len(found) == 1 and found[0].evidence["change_pct"] > 25

    dewa = [txn_factory(date(2026, m, 6), -(400 + m * 37), "dewa bill", Category.UTILITIES) for m in range(7, 13)]
    assert detect_subscription_changes(dewa, DEC, CFG) == []
