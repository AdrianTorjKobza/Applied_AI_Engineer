import asyncio

from app.providers.base import ProviderRequest, ProviderResponse, ProviderUnavailableError
from app.schemas.openai import ChatMessage
from app.services.router.heuristic import HeuristicClassifier
from app.services.router.llm_judge import LLMJudgeClassifier

HARD = [ChatMessage(role="user", content="Prove Fermat's little theorem step by step.")]


class FakeJudge:
    name = "fake"

    def __init__(self, content: str = "", error: Exception | None = None, delay: float = 0) -> None:
        self.content, self.error, self.delay = content, error, delay
        self.requests: list[ProviderRequest] = []

    async def chat(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return ProviderResponse(
            content=self.content, model=request.model, prompt_tokens=1, completion_tokens=1
        )

    async def health(self) -> bool:
        return True


def judge(provider: FakeJudge, timeout: float = 1.0) -> LLMJudgeClassifier:
    return LLMJudgeClassifier(provider, "qwen2.5:0.5b", timeout, HeuristicClassifier())


async def test_valid_verdict_is_used() -> None:
    provider = FakeJudge('{"tier": "easy", "reason": "short factual"}')
    decision = await judge(provider).classify(HARD)
    assert decision.tier == "easy"
    assert decision.strategy == "llm_judge"
    # Structured output requested and prompt rendered from the template file.
    req = provider.requests[0]
    assert req.response_format is not None and req.temperature == 0
    assert "Prove Fermat" in req.messages[0].content


async def test_invalid_json_falls_back_to_heuristic() -> None:
    decision = await judge(FakeJudge("not json")).classify(HARD)
    assert decision.tier == "hard"
    assert decision.strategy == "heuristic"
    assert decision.reasons[-1] == "judge_fallback:ValidationError"


async def test_provider_error_falls_back() -> None:
    decision = await judge(FakeJudge(error=ProviderUnavailableError("down"))).classify(HARD)
    assert decision.reasons[-1] == "judge_fallback:ProviderUnavailableError"


async def test_timeout_falls_back() -> None:
    decision = await judge(FakeJudge('{"tier":"easy"}', delay=0.5), timeout=0.01).classify(HARD)
    assert decision.reasons[-1] == "judge_fallback:TimeoutError"
