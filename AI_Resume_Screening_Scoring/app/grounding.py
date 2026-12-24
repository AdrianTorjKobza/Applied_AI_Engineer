"""Verify that evidence quoted by the LLM really exists in the CV text."""

import re
import unicodedata

_MARKDOWN = re.compile(r"[*_`#>|]")
_WS = re.compile(r"\s+")
_TRANSLATE = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                            "\u2013": "-", "\u2014": "-", "\u2022": " "})
MIN_QUOTE_CHARS = 4


def normalise(text: str) -> str:
    """Lower-case, strip Markdown symbols, unify quotes/dashes and collapse whitespace."""
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    text = _MARKDOWN.sub(" ", text)
    return _WS.sub(" ", text).strip().lower().strip(" .,;:")


def is_grounded(quote: str, source_text: str) -> bool:
    """Return True when every fragment of ``quote`` appears verbatim in ``source_text``.

    Fragments are split on ellipses so the model may shorten a long sentence with "...".
    """
    source = normalise(source_text)
    fragments = [normalise(f) for f in re.split(r"\.\.\.|\u2026", quote)]
    fragments = [f for f in fragments if f]
    if not fragments or sum(len(f) for f in fragments) < MIN_QUOTE_CHARS:
        return False
    return all(f in source for f in fragments)


def find_ungrounded(quotes: list[str], source_text: str) -> list[str]:
    """Return the quotes that cannot be found in the source text."""
    return [q for q in quotes if not is_grounded(q, source_text)]
