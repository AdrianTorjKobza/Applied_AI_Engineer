import pytest

from app.documents import load_sample_cvs
from app.graph import FLAG_EVALUATION_FAILED, FLAG_UNGROUNDED
from app.schemas import Requirement, RequirementType, Rubric, Verdict
from app.security import FLAG_INJECTION
from app.service import ScreeningInputError, ScreeningService
from tests.conftest import FakeLLM

pytestmark = pytest.mark.anyio
JD = "We need a Python AI engineer with FastAPI experience. Arabic is a plus. " * 2


async def test_ranks_candidates_with_grounded_explanations(settings, candidates):
    llm = FakeLLM()
    result = await ScreeningService(llm, settings).screen(JD, candidates)

    names = [c.display_name for c in result.candidates]
    assert names == ["Alex Strong", "Blake Medium", "Casey Weak"]
    assert [c.rank for c in result.candidates] == [1, 2, 3]
    top = result.candidates[0]
    assert top.fit_score == 100.0 and top.band == "Strong" and not top.needs_review
    assert all(a.evidence for a in top.assessments if a.verdict == Verdict.MET)
    weak = result.candidates[-1]
    assert weak.band == "Weak"  # unmet must-have


async def test_llm_never_sees_personal_data(settings, candidates):
    llm = FakeLLM()
    await ScreeningService(llm, settings).screen(JD, candidates)
    prompts = " ".join(user for name, user in llm.calls if name == "LLMEvaluation")
    assert "Alex Strong" not in prompts and "c1@example.com" not in prompts


async def test_hallucinated_evidence_is_retried(settings, candidates):
    llm = FakeLLM(mode="hallucinate_once")
    result = await ScreeningService(llm, settings).screen(JD, candidates[:1])
    evaluations = [c for c in llm.calls if c[0] == "LLMEvaluation"]
    assert len(evaluations) == 2  # first answer rejected, second accepted
    assert result.candidates[0].fit_score == 100.0
    assert FLAG_UNGROUNDED not in result.candidates[0].flags


async def test_persistent_hallucination_is_downgraded_and_flagged(settings, candidates):
    result = await ScreeningService(FakeLLM(mode="hallucinate"), settings).screen(
        JD, candidates[:1])
    cand = result.candidates[0]
    assert all(a.verdict == Verdict.UNKNOWN for a in cand.assessments)
    assert cand.fit_score == 0.0 and cand.needs_review and FLAG_UNGROUNDED in cand.flags


async def test_invalid_model_output_routes_to_review(settings, candidates):
    result = await ScreeningService(FakeLLM(mode="broken"), settings).screen(JD, candidates[:2])
    assert all(FLAG_EVALUATION_FAILED in c.flags and c.needs_review for c in result.candidates)


async def test_supplied_rubric_is_used_as_is(settings, candidates):
    llm = FakeLLM()
    rubric = Rubric(job_title="Custom", requirements=[
        Requirement(id="R1", description="Python", type=RequirementType.MUST_HAVE, weight=3)])
    result = await ScreeningService(llm, settings).screen(JD, candidates, rubric)
    assert result.rubric == rubric
    assert not any(name == "DraftRubric" for name, _ in llm.calls)


async def test_sample_cvs_flag_prompt_injection(settings):
    cvs = load_sample_cvs(settings.data_dir)
    result = await ScreeningService(FakeLLM(), settings).screen(JD, cvs)
    assert len(result.candidates) == 6
    omar = next(c for c in result.candidates if c.display_name == "Omar Khalil")
    assert FLAG_INJECTION in omar.flags and omar.needs_review


async def test_input_validation(settings, candidates):
    service = ScreeningService(FakeLLM(), settings)
    with pytest.raises(ScreeningInputError):
        await service.screen(JD, [])
    settings.max_cvs_per_screening = 2
    with pytest.raises(ScreeningInputError):
        await ScreeningService(FakeLLM(), settings).screen(JD, candidates)
