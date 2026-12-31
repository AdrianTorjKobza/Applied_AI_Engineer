"""Lightweight PHI redaction for log output.

This is a defence-in-depth measure: the application already avoids logging
report text. Swap ``redact_phi`` for Microsoft Presidio if you need NER-based
de-identification (e.g. free-text names without a "Patient:" label).
"""

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("MRN", re.compile(r"\b(?:MRN|Medical Record(?: Number)?)\s*[:#]?\s*[\w-]+", re.IGNORECASE)),
    (
        "NAME",
        re.compile(r"\b(?:Patient(?: Name)?|Name)\s*:\s*[A-Z][\w'-]*(?:[ \t]+[A-Z][\w'-]*){0,3}"),
    ),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("DATE", re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b")),
    ("PHONE", re.compile(r"(?<!\w)\+?\d{1,3}[\s.-]?\(?\d{2,4}\)?[\s.-]\d{3}[\s.-]?\d{3,4}\b")),
]


def redact_phi(text: str) -> str:
    """Replace common PHI patterns with ``[REDACTED_<TYPE>]`` tokens."""
    for label, pattern in _PATTERNS:
        text = pattern.sub(f"[REDACTED_{label}]", text)
    return text
