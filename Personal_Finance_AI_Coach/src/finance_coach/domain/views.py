"""Lightweight immutable views used by the pure (DB-free) analytics functions."""

from dataclasses import dataclass
from datetime import date

from finance_coach.domain.enums import Category


@dataclass(frozen=True, slots=True)
class TxnView:
    """A transaction reduced to what analytics needs. ``amount`` < 0 means money out."""

    id: int
    booked_on: date
    amount: float
    merchant: str
    category: Category

    @property
    def spend(self) -> float:
        """Positive outflow amount (0 for inflows)."""
        return -self.amount if self.amount < 0 else 0.0
