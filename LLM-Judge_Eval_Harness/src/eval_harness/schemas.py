"""Pydantic models shared across the harness."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field


class GoldenCase(BaseModel):
    """One golden test case, scored by the LLM judge against its rubric."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_.-]+$")
    inputs: dict[str, str] = Field(min_length=1, description="Values for the prompt variables")
    reference: str | None = None
    rubric: str = Field(min_length=20)
    tags: list[str] = Field(default_factory=list)
    critical: bool = False


class JudgeVerdict(BaseModel):
    """Structured output of a single judge vote.

    ``reasoning`` is declared first so the model writes its assessment before deciding.
    """

    reasoning: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)


class AggregatedVerdict(BaseModel):
    """Majority decision across several judge votes."""

    passed: bool
    score: float = Field(ge=0.0, le=1.0, description="Mean score across votes")
    agreement: float = Field(ge=0.0, le=1.0, description="Share of votes matching the majority")
    votes: int = Field(ge=1)
    reasoning: str


class CaseResult(BaseModel):
    """Outcome for one golden case."""

    case_id: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    agreement: float = Field(ge=0.0, le=1.0)
    votes: int = Field(ge=0)
    critical: bool = False
    tags: list[str] = Field(default_factory=list)
    output: str | None = None
    reasoning: str | None = None
    error: str | None = Field(None, description="Infra/judge failure, not a failed answer")
    latency_ms: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def unstable(self) -> bool:
        """True when the judge votes did not all agree."""
        return self.error is None and self.agreement < 1.0


class RunManifest(BaseModel):
    """Everything needed to tell whether two runs are comparable."""

    git_sha: str
    sut_model: str
    judge_model: str
    sut_model_digest: str
    judge_model_digest: str
    prompt_hash: str
    judge_prompt_hash: str
    dataset_hash: str
    judge_votes: int
    temperature: float
    seed: int
    num_ctx: int


class RunReport(BaseModel):
    """Results of one eval run."""

    run_id: str
    created_at: datetime
    duration_s: float
    manifest: RunManifest
    results: list[CaseResult] = Field(min_length=1)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> int:
        return len(self.results)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def passed_count(self) -> int:
        return sum(r.passed for r in self.results)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def pass_rate(self) -> float:
        return self.passed_count / self.total

    @computed_field  # type: ignore[prop-decorator]
    @property
    def mean_score(self) -> float:
        return sum(r.score for r in self.results) / self.total

    @property
    def results_by_id(self) -> dict[str, CaseResult]:
        return {r.case_id: r for r in self.results}


class GateDecision(BaseModel):
    """Verdict of the regression gate."""

    passed: bool
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    regressed_cases: list[str] = Field(default_factory=list)
    fixed_cases: list[str] = Field(default_factory=list)
    unstable_cases: list[str] = Field(default_factory=list)
    baseline_run_id: str | None = None
    pass_rate_delta: float | None = None
    mean_score_delta: float | None = None
