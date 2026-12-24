"""Shared fixtures: a deterministic fake LLM so tests never need Ollama."""

import re

import pytest

from app.config import Settings
from app.llm import LLMOutputError
from app.schemas import (
    CandidateDocument,
    DraftRequirement,
    DraftRubric,
    LLMEvaluation,
    LLMVerdict,
    RequirementType,
    Verdict,
)

KEYWORDS = {"R1": "Python", "R2": "FastAPI", "R3": "Arabic"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings() -> Settings:
    from app.config import PROJECT_ROOT

    return Settings(llm_backoff_base_seconds=0, grounding_max_retries=1,
                    data_dir=PROJECT_ROOT / "data", _env_file=None)


class FakeLLM:
    """Returns rubric / evaluations derived from simple keyword rules.

    mode:
        "good"         - always quote real CV lines
        "hallucinate_once" - first evaluation per candidate quotes invented text
        "hallucinate"  - always quotes invented text
        "broken"       - evaluation always raises LLMOutputError
    """

    model_name = "fake-model"

    def __init__(self, mode: str = "good") -> None:
        self.mode = mode
        self.calls: list[tuple[str, str]] = []  # (schema name, user prompt)
        self._seen: set[str] = set()

    async def generate(self, *, system, user, schema):
        self.calls.append((schema.__name__, user))
        if schema is DraftRubric:
            return DraftRubric(job_title="Python AI Engineer", requirements=[
                DraftRequirement(description="Professional Python experience",
                                 type=RequirementType.MUST_HAVE),
                DraftRequirement(description="Builds APIs with FastAPI",
                                 type=RequirementType.IMPORTANT),
                DraftRequirement(description="Arabic language", type=RequirementType.NICE_TO_HAVE),
            ])
        if self.mode == "broken":
            raise LLMOutputError("bad json")
        cv = re.search(r"<candidate_cv>(.*)</candidate_cv>", user, re.DOTALL).group(1)
        first_time = cv not in self._seen
        self._seen.add(cv)
        invent = self.mode == "hallucinate" or (self.mode == "hallucinate_once" and first_time)
        verdicts = []
        for req_id, keyword in KEYWORDS.items():
            line = next((ln.strip(" -*") for ln in cv.splitlines() if keyword in ln), None)
            if line is None:
                verdicts.append(LLMVerdict(requirement_id=req_id, verdict=Verdict.NOT_MET,
                                           rationale=f"No mention of {keyword}"))
            else:
                quote = "Invented achievement that is not in the CV" if invent else line
                verdicts.append(LLMVerdict(requirement_id=req_id, verdict=Verdict.MET,
                                           evidence=[quote], rationale=f"Mentions {keyword}"))
        return LLMEvaluation(verdicts=verdicts, summary="Fake summary.",
                             interview_probes=["Tell me about your last project."])


def make_candidate(cid: str, name: str, body: str) -> CandidateDocument:
    return CandidateDocument(candidate_id=cid, display_name=name, source_file=f"{cid}.md",
                             raw_text=f"# {name}\n\nEmail: {cid}@example.com\n\n{body}")


@pytest.fixture
def candidates() -> list[CandidateDocument]:
    return [
        make_candidate("c1", "Alex Strong", "- 7 years of Python development\n"
                                            "- Built APIs with FastAPI\n- Arabic (native)"),
        make_candidate("c2", "Blake Medium", "- 5 years of Python development\n"
                                             "- Built APIs with FastAPI"),
        make_candidate("c3", "Casey Weak", "- 10 years of Java development"),
    ]
