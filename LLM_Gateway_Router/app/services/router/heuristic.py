"""Rule-based complexity scoring: fast, deterministic and explainable."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.schemas.gateway import RouteDecision
from app.schemas.openai import ChatMessage
from app.services.tokens import estimate_messages_tokens

REASONING_KEYWORDS: tuple[str, ...] = (
    "prove", "derive", "analyze", "analyse", "compare", "design", "architect",
    "debug", "optimize", "optimise", "refactor", "step by step", "step-by-step",
    "trade-off", "trade-offs", "tradeoff", "explain why", "evaluate", "algorithm",
    "complexity", "implement", "root cause",
)  # fmt: skip
SIMPLE_PREFIXES: tuple[str, ...] = (
    "what is", "who is", "define", "translate", "hi", "hello", "thanks", "spell",
)  # fmt: skip

_KEYWORD_RE = re.compile(r"\b(" + "|".join(map(re.escape, REASONING_KEYWORDS)) + r")\b")
_NUMBERED_RE = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)


@dataclass(frozen=True)
class HeuristicWeights:
    """Tunable weights; the score is clamped to [0, 1]."""

    first_keyword: float = 0.4
    extra_keyword: float = 0.1
    keyword_cap: float = 0.6
    code_block: float = 0.4
    error_trace: float = 0.1
    long_prompt: float = 0.3
    medium_prompt: float = 0.15
    multi_part: float = 0.15
    deep_conversation: float = 0.1
    simple_intent: float = -0.2
    long_tokens: int = 300
    medium_tokens: int = 100
    simple_max_tokens: int = 30
    deep_turns: int = 6


class HeuristicClassifier:
    """Scores the conversation and routes to 'hard' when score >= threshold."""

    strategy = "heuristic"

    def __init__(self, threshold: float = 0.4, weights: HeuristicWeights | None = None) -> None:
        self._threshold = threshold
        self._w = weights or HeuristicWeights()

    async def classify(self, messages: Sequence[ChatMessage]) -> RouteDecision:
        return self.score(messages)

    def score(self, messages: Sequence[ChatMessage]) -> RouteDecision:
        """Synchronous scoring (pure function, handy for tests and the LLM-judge fallback)."""
        w = self._w
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        text = last_user.lower()
        tokens = estimate_messages_tokens(messages)
        score = 0.0
        reasons: list[str] = []

        keywords = sorted(set(_KEYWORD_RE.findall(text)))
        if keywords:
            score += min(w.keyword_cap, w.first_keyword + w.extra_keyword * (len(keywords) - 1))
            reasons.extend(f"keyword:{k}" for k in keywords[:3])

        if "```" in last_user:
            score += w.code_block
            reasons.append("code_block")
        if "traceback" in text or "exception" in text or "error:" in text:
            score += w.error_trace
            reasons.append("error_trace")

        if tokens > w.long_tokens:
            score += w.long_prompt
            reasons.append(f"long_prompt:{tokens}t")
        elif tokens > w.medium_tokens:
            score += w.medium_prompt
            reasons.append(f"medium_prompt:{tokens}t")

        if last_user.count("?") >= 2 or len(_NUMBERED_RE.findall(last_user)) >= 2:
            score += w.multi_part
            reasons.append("multi_part")

        if len(messages) > w.deep_turns:
            score += w.deep_conversation
            reasons.append("deep_conversation")

        if tokens <= w.simple_max_tokens and text.strip().startswith(SIMPLE_PREFIXES):
            score += w.simple_intent
            reasons.append("simple_intent")

        score = round(max(0.0, min(1.0, score)), 2)
        tier = "hard" if score >= self._threshold else "easy"
        return RouteDecision(tier=tier, score=score, reasons=reasons, strategy=self.strategy)
