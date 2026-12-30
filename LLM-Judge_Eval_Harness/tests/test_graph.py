import pytest

from eval_harness.errors import JudgeOutputError, OllamaUnavailableError
from eval_harness.graph import build_case_graph
from eval_harness.schemas import AggregatedVerdict

from .conftest import make_case

pytestmark = pytest.mark.anyio


class FakeSUT:
    def __init__(self, exc: Exception | None = None) -> None:
        self.exc = exc

    async def generate(self, case):
        if self.exc:
            raise self.exc
        return "answer"


class FakeJudge:
    def __init__(self, verdict=None, exc=None) -> None:
        self.verdict, self.exc, self.calls = verdict, exc, 0

    async def score(self, case, answer):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.verdict


VERDICT = AggregatedVerdict(passed=True, score=0.9, agreement=1.0, votes=3, reasoning="ok")


async def test_happy_path() -> None:
    graph = build_case_graph(FakeSUT(), FakeJudge(VERDICT))
    result = (await graph.ainvoke({"case": make_case("c1", critical=True)}))["result"]
    assert result.passed and result.score == 0.9 and result.critical and result.output == "answer"


async def test_sut_error_skips_judge_and_records_error() -> None:
    judge = FakeJudge(VERDICT)
    graph = build_case_graph(FakeSUT(OllamaUnavailableError("down")), judge)
    result = (await graph.ainvoke({"case": make_case()}))["result"]
    assert not result.passed and "sut" in result.error and judge.calls == 0


async def test_judge_error_recorded() -> None:
    graph = build_case_graph(FakeSUT(), FakeJudge(exc=JudgeOutputError("bad json")))
    result = (await graph.ainvoke({"case": make_case()}))["result"]
    assert not result.passed and "judge" in result.error and result.output == "answer"
