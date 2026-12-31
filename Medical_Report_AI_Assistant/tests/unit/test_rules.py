import pytest

from app.rules.engine import CriticalValueRules


def ids(rules: CriticalValueRules, text: str) -> set[str]:
    return {f.rule_id for f in rules.evaluate(text)}


@pytest.mark.parametrize(
    "text",
    [
        "Large right pneumothorax.",
        "Small apical pneumothorax is present.",
        "No pleural effusion, but there is a small apical pneumothorax.",
    ],
)
def test_keyword_positive(rules: CriticalValueRules, text: str) -> None:
    assert "pneumothorax" in ids(rules, text)


@pytest.mark.parametrize(
    "text",
    [
        "No pneumothorax.",
        "No evidence of pleural effusion or pneumothorax.",
        "Pneumothorax is not seen.",
        "Previously noted pneumothorax has resolved.",
        "Negative for pulmonary embolism.",
    ],
)
def test_negated_keywords_are_not_flagged(rules: CriticalValueRules, text: str) -> None:
    assert ids(rules, text) == set()


def test_numeric_threshold_high(rules: CriticalValueRules) -> None:
    flags = rules.evaluate("Potassium 6.8 mmol/L (H)\nSodium 138 mmol/L")
    assert [f.rule_id for f in flags] == ["potassium_high"]
    assert flags[0].evidence_quote == "Potassium 6.8 mmol/L (H)"


def test_numeric_within_range_not_flagged(rules: CriticalValueRules) -> None:
    assert ids(rules, "Potassium: 4.1 mmol/L\nSodium: 139 mmol/L\nHemoglobin 13.2 g/dL") == set()


def test_abbreviated_analyte(rules: CriticalValueRules) -> None:
    assert "hemoglobin_low" in ids(rules, "Hgb 6.4 g/dL")


def test_hba1c_is_not_confused_with_hemoglobin(rules: CriticalValueRules) -> None:
    assert ids(rules, "HbA1c 6.5 %") == set()


def test_one_flag_per_rule(rules: CriticalValueRules) -> None:
    flags = rules.evaluate("Pneumothorax on the right.\nPneumothorax persists.")
    assert len([f for f in flags if f.rule_id == "pneumothorax"]) == 1
