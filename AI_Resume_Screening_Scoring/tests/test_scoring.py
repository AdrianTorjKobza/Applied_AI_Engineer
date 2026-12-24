from app.schemas import Requirement, RequirementAssessment, RequirementType, Verdict
from app.scoring import confidence, fit_band, fit_score

REQS = [
    Requirement(id="R1", description="Python", type=RequirementType.MUST_HAVE, weight=3),
    Requirement(id="R2", description="FastAPI", type=RequirementType.IMPORTANT, weight=2),
    Requirement(id="R3", description="Arabic", type=RequirementType.NICE_TO_HAVE, weight=1),
]


def assess(*verdicts: Verdict) -> list[RequirementAssessment]:
    return [RequirementAssessment(requirement_id=r.id, description=r.description, type=r.type,
                                  verdict=v) for r, v in zip(REQS, verdicts, strict=True)]


def test_all_met_scores_100_and_strong():
    a = assess(Verdict.MET, Verdict.MET, Verdict.MET)
    assert fit_score(REQS, a) == 100.0
    assert fit_band(100.0, a) == "Strong"
    assert confidence(a) == "High"


def test_partial_counts_half():
    a = assess(Verdict.MET, Verdict.PARTIAL, Verdict.NOT_MET)
    assert fit_score(REQS, a) == round(100 * (3 + 1) / 6, 1)


def test_missing_must_have_caps_band_at_partial():
    a = assess(Verdict.NOT_MET, Verdict.MET, Verdict.MET)
    # Even if the numeric score were high, an unmet must-have can never be Strong/Good.
    assert fit_band(90.0, a) == "Partial"


def test_unknowns_reduce_confidence():
    assert confidence(assess(Verdict.MET, Verdict.UNKNOWN, Verdict.MET)) == "Low"
    assert confidence([]) == "Low"
