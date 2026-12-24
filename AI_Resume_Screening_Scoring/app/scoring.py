"""Deterministic scoring. The LLM gives verdicts; the score is always computed here."""

from app.schemas import Requirement, RequirementAssessment, RequirementType, Verdict

DEFAULT_WEIGHTS: dict[RequirementType, int] = {
    RequirementType.MUST_HAVE: 3,
    RequirementType.IMPORTANT: 2,
    RequirementType.NICE_TO_HAVE: 1,
}
VERDICT_POINTS: dict[Verdict, float] = {
    Verdict.MET: 1.0,
    Verdict.PARTIAL: 0.5,
    Verdict.NOT_MET: 0.0,
    Verdict.UNKNOWN: 0.0,
}
BANDS: list[tuple[float, str]] = [(80, "Strong"), (65, "Good"), (50, "Partial"), (0, "Weak")]


def default_weight(req_type: RequirementType) -> int:
    return DEFAULT_WEIGHTS[req_type]


def fit_score(requirements: list[Requirement], assessments: list[RequirementAssessment]) -> float:
    """Weighted share of requirements met, on a 0-100 scale."""
    verdicts = {a.requirement_id: a.verdict for a in assessments}
    total = sum(r.weight for r in requirements)
    earned = sum(r.weight * VERDICT_POINTS[verdicts.get(r.id, Verdict.UNKNOWN)] for r in requirements)
    return round(100 * earned / total, 1) if total else 0.0


def fit_band(score: float, assessments: list[RequirementAssessment]) -> str:
    """Map a score to a band. An unmet must-have caps the band at 'Partial'."""
    band = next(label for threshold, label in BANDS if score >= threshold)
    must_have_missing = any(
        a.type == RequirementType.MUST_HAVE and a.verdict == Verdict.NOT_MET for a in assessments
    )
    if must_have_missing and band in {"Strong", "Good"}:
        return "Partial"
    return band


def confidence(assessments: list[RequirementAssessment]) -> str:
    """Confidence drops as more requirements cannot be assessed from the CV."""
    if not assessments:
        return "Low"
    unknown_share = sum(a.verdict == Verdict.UNKNOWN for a in assessments) / len(assessments)
    if unknown_share <= 0.10:
        return "High"
    if unknown_share <= 0.30:
        return "Medium"
    return "Low"


def headline(assessments: list[RequirementAssessment]) -> str:
    """One-line, fully deterministic explanation built from the verdicts."""
    must = [a for a in assessments if a.type == RequirementType.MUST_HAVE]
    must_met = sum(a.verdict == Verdict.MET for a in must)
    met = sum(a.verdict == Verdict.MET for a in assessments)
    gaps = [a.description for a in assessments
            if a.verdict == Verdict.NOT_MET and a.type != RequirementType.NICE_TO_HAVE]
    text = f"Meets {met} of {len(assessments)} requirements ({must_met} of {len(must)} must-haves)."
    if gaps:
        text += " Main gap: " + gaps[0] + "."
    return text
