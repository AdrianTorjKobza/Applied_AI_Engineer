"""Simple PII redaction so the LLM evaluates skills and experience, not identity.

This is a POC-level, regex-based approach. A production system should use a dedicated
PII/NER service and support Arabic names and formats.
"""

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL = re.compile(r"(https?://\S+|www\.\S+|linkedin\.com/\S+|github\.com/\S+)", re.IGNORECASE)
PHONE_CANDIDATE = re.compile(r"\+?\(?\d[\d\s().-]{6,}\d")
SENSITIVE_FIELD = re.compile(
    r"\b(name|date of birth|dob|birth ?date|age|gender|sex|nationality|citizenship|"
    r"marital status|religion|address|photo)(\**\s*:\s*)[^|\n]+",
    re.IGNORECASE,
)
FIRST_HEADING = re.compile(r"^\s*#\s+.+$", re.MULTILINE)


def _redact_phone(match: re.Match[str]) -> str:
    value = match.group(0)
    digits = sum(ch.isdigit() for ch in value)
    # Avoid redacting year ranges such as "2012 - 2016" (8 digits, no leading '+').
    return "[PHONE]" if value.startswith("+") or digits >= 9 else value


def redact_pii(text: str) -> str:
    """Replace personal identifiers and protected attributes with placeholders."""
    text = FIRST_HEADING.sub("# [CANDIDATE]", text, count=1)
    text = SENSITIVE_FIELD.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED] ", text)
    text = EMAIL.sub("[EMAIL]", text)
    text = URL.sub("[URL]", text)
    return PHONE_CANDIDATE.sub(_redact_phone, text)
