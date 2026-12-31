from app.workflow.grounding import grounding_score

SOURCE = "FINDINGS: There is a large right-sided pneumothorax.\nNo pleural   effusion."


def test_exact_quote_scores_100() -> None:
    assert grounding_score("large right-sided pneumothorax", SOURCE) == 100.0


def test_whitespace_and_case_drift_is_tolerated() -> None:
    assert grounding_score("NO PLEURAL EFFUSION", SOURCE) == 100.0


def test_minor_copy_error_still_passes_threshold() -> None:
    assert grounding_score("large right sided pneumothorax", SOURCE) >= 85


def test_invented_quote_fails() -> None:
    assert grounding_score("displaced fracture of the left seventh rib", SOURCE) < 85


def test_empty_quote_scores_zero() -> None:
    assert grounding_score("  ", SOURCE) == 0.0
