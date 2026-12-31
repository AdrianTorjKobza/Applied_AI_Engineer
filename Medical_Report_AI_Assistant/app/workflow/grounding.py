"""Deterministic verification that LLM evidence quotes exist in the source text."""

import re

from rapidfuzz import fuzz

_WS = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().lower()


def grounding_score(evidence_quote: str, source_text: str) -> float:
    """Return 0-100 similarity of the best-matching source span for the quote.

    ``partial_ratio`` tolerates minor whitespace/punctuation drift that small
    models introduce when copying, while still rejecting invented content.
    """
    quote = _norm(evidence_quote)
    if len(quote) < 3:
        return 0.0
    source = _norm(source_text)
    if quote in source:
        return 100.0
    return float(fuzz.partial_ratio(quote, source))
