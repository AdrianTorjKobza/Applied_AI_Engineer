"""Deterministic critical-value rules (keywords with negation + numeric thresholds)."""

import operator
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from app.schemas.findings import CriticalFlag

_OPS: dict[str, Callable[[float, float], bool]] = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
}
_SENTENCE_SPLIT = re.compile(r"(?<=[.;!?])\s+|\n+")
_WORD = re.compile(r"[a-z]+")


class KeywordRule(BaseModel):
    id: str
    patterns: list[str]
    message: str
    severity: Literal["high", "medium"] = "high"


class NumericRule(BaseModel):
    id: str
    analyte_patterns: list[str]
    operator: Literal[">", ">=", "<", "<="]
    threshold: float
    unit: str = ""
    message: str
    severity: Literal["high", "medium"] = "high"


class RulesConfig(BaseModel):
    version: int = 1
    negation_window_words: int = Field(6, ge=1)
    pre_negation_cues: list[str] = Field(default_factory=list)
    post_negation_cues: list[str] = Field(default_factory=list)
    negation_terminators: list[str] = Field(default_factory=lambda: ["but", "however", "although", "except"])
    keyword_rules: list[KeywordRule] = Field(default_factory=list)
    numeric_rules: list[NumericRule] = Field(default_factory=list)


@dataclass(frozen=True)
class _CompiledNumeric:
    rule: NumericRule
    regex: re.Pattern[str]


class CriticalValueRules:
    """Evaluates clinician-maintained rules against report text.

    Keyword matches are suppressed when a negation cue appears shortly before
    ("no pneumothorax") or after ("pneumothorax is excluded") within the same
    sentence: a simplified NegEx approach.
    """

    def __init__(self, config: RulesConfig) -> None:
        self._cfg = config
        self._keyword = [
            (rule, [re.compile(rf"\b{p}\b", re.IGNORECASE) for p in rule.patterns])
            for rule in config.keyword_rules
        ]
        self._numeric = [
            _CompiledNumeric(
                rule,
                re.compile(
                    rf"(?:{'|'.join(rule.analyte_patterns)})[^\d\n]{{0,25}}?(\d+(?:\.\d+)?)",
                    re.IGNORECASE,
                ),
            )
            for rule in config.numeric_rules
        ]
        self._pre = [c.lower() for c in config.pre_negation_cues]
        self._post = [c.lower() for c in config.post_negation_cues]
        self._terminators = frozenset(t.lower() for t in config.negation_terminators)

    @classmethod
    def from_yaml(cls, path: Path) -> "CriticalValueRules":
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(RulesConfig.model_validate(data))

    def evaluate(self, text: str) -> list[CriticalFlag]:
        """Return at most one flag per rule, in rule order."""
        sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s and s.strip()]
        flags: list[CriticalFlag] = []
        for rule, patterns in self._keyword:
            hit = self._first_keyword_hit(sentences, patterns)
            if hit:
                flags.append(self._flag(rule.id, rule.message, rule.severity, hit))
        for compiled in self._numeric:
            hit = self._first_numeric_hit(text, compiled)
            if hit:
                num = compiled.rule
                flags.append(self._flag(num.id, num.message, num.severity, hit))
        return flags

    def _first_keyword_hit(self, sentences: list[str], patterns: list[re.Pattern[str]]) -> str | None:
        for sentence in sentences:
            for pattern in patterns:
                for match in pattern.finditer(sentence):
                    if not self._is_negated(sentence, match.start(), match.end()):
                        return sentence
        return None

    def _is_negated(self, sentence: str, start: int, end: int) -> bool:
        window = self._cfg.negation_window_words
        before_words = _WORD.findall(sentence[:start].lower())[-window:]
        after_words = _WORD.findall(sentence[end:].lower())[:window]
        # A terminator ("no effusion, but small pneumothorax") ends the negation scope.
        for i in range(len(before_words) - 1, -1, -1):
            if before_words[i] in self._terminators:
                before_words = before_words[i + 1 :]
                break
        for i, word in enumerate(after_words):
            if word in self._terminators:
                after_words = after_words[:i]
                break
        before, after = " ".join(before_words), " ".join(after_words)
        padded_before, padded_after = f" {before} ", f" {after} "
        return any(f" {cue} " in padded_before for cue in self._pre) or any(
            f" {cue} " in padded_after for cue in self._post
        )

    @staticmethod
    def _first_numeric_hit(text: str, compiled: _CompiledNumeric) -> str | None:
        compare = _OPS[compiled.rule.operator]
        for line in text.splitlines():
            match = compiled.regex.search(line)
            if match and compare(float(match.group(1)), compiled.rule.threshold):
                return line.strip()
        return None

    @staticmethod
    def _flag(rule_id: str, message: str, severity: Literal["high", "medium"], evidence: str) -> CriticalFlag:
        return CriticalFlag(
            rule_id=rule_id, message=message, severity=severity, evidence_quote=evidence[:300]
        )
