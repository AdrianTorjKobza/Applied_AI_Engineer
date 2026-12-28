"""Recurring-charge (subscription) detection (pure)."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from finance_coach.domain.enums import NON_SPEND, Category
from finance_coach.domain.views import TxnView


@dataclass(frozen=True, slots=True)
class RecurringSeries:
    """A run of roughly monthly charges at the same merchant (oldest first)."""

    merchant: str
    category: Category
    txns: tuple[TxnView, ...]

    @property
    def last(self) -> TxnView:
        return self.txns[-1]


def detect_recurring(
    txns: Iterable[TxnView], min_occurrences: int = 3, min_gap_days: int = 25, max_gap_days: int = 35
) -> list[RecurringSeries]:
    """Find merchants whose most recent outflows repeat with a monthly cadence."""
    by_merchant: dict[str, list[TxnView]] = defaultdict(list)
    for t in txns:
        if t.amount < 0 and t.category not in NON_SPEND:
            by_merchant[t.merchant].append(t)

    series: list[RecurringSeries] = []
    for merchant, items in by_merchant.items():
        items.sort(key=lambda t: (t.booked_on, t.id))
        run = [items[-1]]
        for earlier in reversed(items[:-1]):
            gap = (run[0].booked_on - earlier.booked_on).days
            if not min_gap_days <= gap <= max_gap_days:
                break
            run.insert(0, earlier)
        if len(run) >= min_occurrences:
            series.append(RecurringSeries(merchant=merchant, category=run[-1].category, txns=tuple(run)))
    return series
