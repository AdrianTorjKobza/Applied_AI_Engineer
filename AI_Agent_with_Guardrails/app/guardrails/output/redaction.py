"""Secret redaction applied to tool results and final answers."""

import re

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # key = value style secrets: keep the key, hide the value.
    # Matches prefixed keys too (db_password, client_secret). The value stops at
    # whitespace, quotes, backslashes or commas so JSON-encoded text stays intact.
    re.compile(
        r"(?i)\b([\w-]*(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|token|private[_-]?key))(\s*[:=]\s*)([^\s\"\\,]+)"
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),  # OpenAI-style keys
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key id
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),  # GitHub tokens
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
)

REDACTED = "[REDACTED]"


def redact_secrets(text: str) -> tuple[str, int]:
    """Return ``(redacted_text, number_of_redactions)``."""
    count = 0

    def _kv(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group(1)}{match.group(2)}{REDACTED}"

    text = _SECRET_PATTERNS[0].sub(_kv, text)
    for pattern in _SECRET_PATTERNS[1:]:
        text, n = pattern.subn(REDACTED, text)
        count += n
    return text, count
