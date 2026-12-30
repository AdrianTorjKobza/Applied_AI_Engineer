import pytest

from eval_harness.errors import JudgeOutputError
from eval_harness.judge import LLMJudge
from eval_harness.prompts import PromptLibrary

from .conftest import make_case, verdict_json

pytestmark = pytest.mark.anyio


class FakeChat:
    def __init__(self, outputs: list[str]) -> None:
        self.outputs = list(outputs)
        self.calls: list[dict] = []

    async def chat(self, model, messages, *, schema=None, seed=None) -> str:
        self.calls.append({"schema": schema, "seed": seed, "prompt": messages[0]["content"]})
        return self.outputs.pop(0)


def _judge(settings, outputs, votes=3):
    fake = FakeChat(outputs)
    judge = LLMJudge(fake, "judge", PromptLibrary(settings.prompts_dir), votes=votes, base_seed=42)
    return judge, fake


async def test_unanimous_pass(settings) -> None:
    judge, fake = _judge(settings, [verdict_json(True, 1.0)] * 3)
    verdict = await judge.score(make_case(), "answer")
    assert verdict.passed and verdict.agreement == 1.0 and verdict.votes == 3
    assert sorted(c["seed"] for c in fake.calls) == [42, 43, 44]
    assert fake.calls[0]["schema"]["required"] == ["reasoning", "passed", "score"]


async def test_split_vote_uses_majority(settings) -> None:
    outputs = [verdict_json(False, 0.5, "Missed X"), verdict_json(True, 1.0),
               verdict_json(False, 0.0, "Missed Y")]
    judge, _ = _judge(settings, outputs)
    verdict = await judge.score(make_case(), "answer")
    assert verdict.passed is False
    assert verdict.agreement == pytest.approx(2 / 3)
    assert verdict.score == pytest.approx(0.5)
    assert verdict.reasoning == "Missed X"


async def test_invalid_json_is_retried_once(settings) -> None:
    judge, fake = _judge(settings, ["not json", verdict_json()], votes=1)
    assert (await judge.score(make_case(), "a")).passed
    assert len(fake.calls) == 2


async def test_invalid_twice_raises(settings) -> None:
    judge, _ = _judge(settings, ["nope", '{"passed": "maybe"}'], votes=1)
    with pytest.raises(JudgeOutputError):
        await judge.score(make_case("c9"), "a")


async def test_prompt_contains_rubric_reference_and_answer(settings) -> None:
    judge, _ = _judge(settings, [])
    prompt = judge.build_prompt(make_case(reference="REF", rubric="PASS only if RUBRIC-X holds."),
                                "ANSWER-Y")
    assert "REF" in prompt and "RUBRIC-X" in prompt and "ANSWER-Y" in prompt
    assert "- customer_message: hello" in prompt
