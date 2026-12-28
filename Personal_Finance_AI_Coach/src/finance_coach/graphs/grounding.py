"""Grounding validator: every number and metric id in generated advice must exist in the snapshot."""

import re
from collections.abc import Iterable

from finance_coach.domain.schemas import LLMAdvice, LLMChatAnswer, Metric

_NUMBER_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s?%)?")
_ALWAYS_ALLOWED = {50.0, 30.0, 20.0}  # the 50/30/20 rule itself
_ROUND_PCT_TARGETS = {float(x) for x in range(5, 55, 5)}
_SAVING_PREFIXES = ("cut20_saving_", "over_budget_")
_MAX_FEEDBACK = 6


def extract_numbers(text: str) -> list[tuple[float, bool]]:
    """Return ``(value, is_percent)`` pairs found in ``text``."""
    found: list[tuple[float, bool]] = []
    for match in _NUMBER_RE.finditer(text):
        value = float(match.group(1).replace(",", "") + (match.group(2) or ""))
        found.append((value, bool(match.group(3))))
    return found


def _matches(value: float, allowed: Iterable[float]) -> bool:
    return any(abs(value - a) <= max(1.0, 0.03 * a) for a in allowed)


def _is_benign(value: float, is_percent: bool) -> bool:
    """Small counts/days, years and round percentage targets do not need a metric."""
    if value in _ALWAYS_ALLOWED:
        return True
    if is_percent and value in _ROUND_PCT_TARGETS:
        return True
    return (value <= 31 and value.is_integer()) or (1900 <= value <= 2100 and value.is_integer())


def check_text(text: str, allowed: set[float]) -> list[str]:
    """Return error messages for numbers in ``text`` that are not grounded."""
    errors = []
    for value, is_percent in extract_numbers(text):
        if _is_benign(value, is_percent) or _matches(value, allowed):
            continue
        errors.append(f"The number {value:,.2f}{'%' if is_percent else ''} is not in the METRICS table.")
    return errors


def validate_grounding(draft: LLMAdvice | LLMChatAnswer, metrics: dict[str, Metric]) -> list[str]:
    """Validate ids, numbers and savings estimates. Empty list = grounded."""
    allowed = {abs(m.value) for m in metrics.values()}
    errors: list[str] = []

    def check_ids(ids: list[str]) -> None:
        for metric_id in ids:
            if metric_id not in metrics:
                errors.append(f"Unknown metric id '{metric_id}'. Use only ids from the METRICS table.")

    if isinstance(draft, LLMAdvice):
        errors += check_text(draft.summary, allowed)
        for insight in draft.insights:
            check_ids(insight.metric_ids)
            errors += check_text(f"{insight.title} {insight.detail}", allowed)
        savings_allowed = {abs(m.value) for k, m in metrics.items() if k.startswith(_SAVING_PREFIXES)}
        for action in draft.actions:
            check_ids(action.metric_ids)
            errors += check_text(action.action, allowed)
            saving = action.estimated_monthly_saving
            if saving is not None and saving > 0 and not _matches(saving, savings_allowed):
                errors.append(
                    f"estimated_monthly_saving {saving:,.2f} must be copied from a cut20_saving_* or "
                    "over_budget_* metric, or be null."
                )
    else:
        check_ids(draft.metric_ids)
        errors += check_text(draft.answer, allowed)

    # De-duplicate while preserving order, and keep feedback short for the model.
    return list(dict.fromkeys(errors))[:_MAX_FEEDBACK]
