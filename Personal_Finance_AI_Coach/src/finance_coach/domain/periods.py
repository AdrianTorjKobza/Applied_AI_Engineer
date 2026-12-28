"""Helpers for ``YYYY-MM`` budgeting periods."""

import calendar
from datetime import date
from typing import Annotated

from pydantic import StringConstraints

Period = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


def period_of(day: date) -> str:
    """Return the ``YYYY-MM`` period containing ``day``."""
    return f"{day.year:04d}-{day.month:02d}"


def month_bounds(period: str) -> tuple[date, date]:
    """Return the first and last day of ``period``."""
    year, month = (int(part) for part in period.split("-"))
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def previous_periods(period: str, count: int) -> list[str]:
    """Return the ``count`` periods before ``period``, most recent first."""
    year, month = (int(part) for part in period.split("-"))
    result: list[str] = []
    for _ in range(count):
        month -= 1
        if month == 0:
            year, month = year - 1, 12
        result.append(f"{year:04d}-{month:02d}")
    return result


def effective_as_of(period: str, today: date) -> date:
    """Clamp ``today`` into ``period`` so past months are treated as complete."""
    start, end = month_bounds(period)
    return min(max(today, start), end)
