"""Rubric-based LLM judge with majority voting."""

import asyncio
import logging
from collections import Counter
from typing import Any, Protocol

from pydantic import ValidationError

from eval_harness.errors import JudgeOutputError
from eval_harness.prompts import PromptLibrary, render
from eval_harness.schemas import AggregatedVerdict, GoldenCase, JudgeVerdict

logger = logging.getLogger(__name__)

_VERDICT_SCHEMA = JudgeVerdict.model_json_schema()
_MAX_PARSE_ATTEMPTS = 2


class ChatClient(Protocol):
    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> str: ...


class LLMJudge:
    """Scores an answer against a case rubric.

    Runs ``votes`` independent judgements with different seeds and takes the majority,
    which reduces the effect of a single noisy verdict on a small dataset.
    """

    def __init__(
        self, client: ChatClient, model: str, prompts: PromptLibrary, *, votes: int, base_seed: int
    ) -> None:
        self._client = client
        self._model = model
        self._votes = votes
        self._base_seed = base_seed
        self._template = prompts.load(PromptLibrary.JUDGE)

    def build_prompt(self, case: GoldenCase, answer: str) -> str:
        inputs = "\n".join(f"- {key}: {value}" for key, value in case.inputs.items())
        return render(
            self._template,
            {
                "inputs": inputs,
                "reference": case.reference or "N/A",
                "rubric": case.rubric.strip(),
                "answer": answer,
            },
        )

    async def score(self, case: GoldenCase, answer: str) -> AggregatedVerdict:
        prompt = self.build_prompt(case, answer)
        verdicts = await asyncio.gather(
            *(self._vote(case.id, prompt, self._base_seed + i) for i in range(self._votes))
        )
        majority, count = Counter(v.passed for v in verdicts).most_common(1)[0]
        return AggregatedVerdict(
            passed=majority,
            score=sum(v.score for v in verdicts) / len(verdicts),
            agreement=count / len(verdicts),
            votes=len(verdicts),
            reasoning=next(v.reasoning for v in verdicts if v.passed == majority),
        )

    async def _vote(self, case_id: str, prompt: str, seed: int) -> JudgeVerdict:
        messages = [{"role": "user", "content": prompt}]
        for attempt in range(1, _MAX_PARSE_ATTEMPTS + 1):
            raw = await self._client.chat(
                self._model, messages, schema=_VERDICT_SCHEMA, seed=seed
            )
            try:
                return JudgeVerdict.model_validate_json(raw)
            except ValidationError:
                logger.warning("Judge output invalid for %s (attempt %d)", case_id, attempt)
        raise JudgeOutputError(
            f"Case {case_id}: judge output failed validation {_MAX_PARSE_ATTEMPTS} times"
        )
