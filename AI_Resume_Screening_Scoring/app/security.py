"""Input sanitisation: remove hidden content and flag prompt-injection attempts in CVs."""

import re

HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
INVISIBLE_CHARS = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules)",
        r"(rank|rate|score) (me|this candidate|this cv)[^.\n]{0,40}(first|highest|top|100)",
        r"system prompt",
        r"you are now",
        r"disregard (the )?(rubric|instructions)",
    )
]

FLAG_HIDDEN = "hidden_content_removed"
FLAG_INJECTION = "manipulation_suspected"


def sanitize_cv_text(text: str) -> tuple[str, list[str]]:
    """Remove hidden content and detect instruction-like text.

    Returns:
        The cleaned text and a list of flags to show to the recruiter.
    """
    flags: list[str] = []
    hidden_parts = HTML_COMMENT.findall(text)
    cleaned = HTML_COMMENT.sub(" ", text)
    if hidden_parts or INVISIBLE_CHARS.search(cleaned):
        flags.append(FLAG_HIDDEN)
    cleaned = INVISIBLE_CHARS.sub("", cleaned)

    # Check the original text too: hidden instructions are the most suspicious ones.
    if any(p.search(text) for p in INJECTION_PATTERNS):
        flags.append(FLAG_INJECTION)
    return cleaned, flags
