"""Merchant-name normalization and de-duplication hashing (pure functions)."""

import hashlib
import re

_PREFIXES = (
    "pos",
    "purchase",
    "card",
    "apple pay",
    "google pay",
    "samsung pay",
    "debit card",
    "credit card",
    "online",
    "ecom",
    "e-com",
    "ach",
    "inward",
    "outward",
    "ref",
    "payment to",
)
_PREFIX_RE = re.compile(r"^(?:" + "|".join(re.escape(p) for p in _PREFIXES) + r")\b[\s:*-]*")
_NOISE_TOKENS = frozenset(
    {
        # UAE locations and common branch suffixes
        "dubai",
        "abu",
        "dhabi",
        "sharjah",
        "ajman",
        "ae",
        "uae",
        "are",
        "dxb",
        "auh",
        "moe",
        "mall",
        "difc",
        "jlt",
        "jbr",
        "deira",
        "karama",
        "marina",
        "barsha",
        "al",
        "jumeirah",
        "festival",
        "city",
        # legal suffixes and fillers
        "llc",
        "l.l.c",
        "fz",
        "fze",
        "fzco",
        "co",
        "ltd",
        "inc",
        "the",
        "and",
        "of",
    }
)
_DOMAIN_SUFFIX_RE = re.compile(r"\.(com|ae|net|org|co)$")
_NON_WORD_RE = re.compile(r"[^a-z0-9&.' ]+")


def normalize_merchant(raw_description: str, max_tokens: int = 2) -> str:
    """Reduce a raw bank description to a stable merchant key.

    Example:
        ``"POS 4432 CARREFOUR MOE DUBAI AE 12/03"`` -> ``"carrefour"``
        ``"CAREEM RIDE *TRIP 88"`` -> ``"careem ride"``
    """
    text = raw_description.lower().replace("*", " ").replace("/", " ").replace("#", " ")
    text = _NON_WORD_RE.sub(" ", text).strip()
    # Strip stacked prefixes such as "pos purchase card ...".
    previous = None
    while previous != text:
        previous, text = text, _PREFIX_RE.sub("", text).strip()

    tokens: list[str] = []
    for token in text.split():
        token = _DOMAIN_SUFFIX_RE.sub("", token.strip(".'"))
        # Card numbers, references and dates carry no merchant identity.
        if any(ch.isdigit() for ch in token) or len(token) < 2 or token in _NOISE_TOKENS:
            continue
        tokens.append(token)
        if len(tokens) == max_tokens:
            break
    return " ".join(tokens) or "unknown"


def slugify(value: str) -> str:
    """Make an identifier-safe slug, e.g. for metric ids."""
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "x"


def dedup_hash(account: str, booked_on: str, amount: float, raw_description: str, occurrence: int) -> str:
    """Stable hash for idempotent re-imports.

    ``occurrence`` disambiguates genuinely identical rows within one statement
    (e.g. two identical coffees on the same day) while still de-duplicating re-uploads.
    """
    key = f"{account}|{booked_on}|{amount:.2f}|{' '.join(raw_description.lower().split())}|{occurrence}"
    return hashlib.sha256(key.encode()).hexdigest()
