"""Regression test: the deterministic rules must satisfy the golden set without any LLM."""

import json
from pathlib import Path

import pytest

from app.core.config import PROJECT_ROOT
from app.rules.engine import CriticalValueRules

GOLDEN = sorted((PROJECT_ROOT / "evals" / "golden").glob("*.json"))


@pytest.mark.parametrize("path", GOLDEN, ids=lambda p: p.stem)
def test_rules_match_golden_expectations(rules: CriticalValueRules, path: Path) -> None:
    case = json.loads(path.read_text())
    flagged = {f.rule_id for f in rules.evaluate((PROJECT_ROOT / case["sample"]).read_text())}
    assert set(case["expected_critical"]) <= flagged
    assert not flagged & set(case["forbidden_critical"])


def test_golden_set_is_not_empty() -> None:
    assert len(GOLDEN) >= 5
