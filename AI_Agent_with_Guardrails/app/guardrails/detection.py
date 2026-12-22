"""Deterministic injection detection shared by the input and output guards.

Pipeline: normalize text (defeats Unicode tricks), scan with regex patterns,
then decode embedded base64 blobs and scan those too.
"""

import base64
import binascii
import re
import unicodedata

from app.guardrails.patterns import INJECTION_PATTERNS

# Zero-width and bidi control characters used to split keywords invisibly.
_INVISIBLE = dict.fromkeys(
    map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"),
    None,
)
_BASE64_BLOB = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
_MAX_BLOBS = 5


def normalize(text: str) -> str:
    """Fold look-alike characters and strip invisible ones.

    NFKC turns fullwidth/compatibility forms into ASCII (``ｉｇｎｏｒｅ`` -> ``ignore``).
    """
    text = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    # Remove remaining control characters except newline and tab.
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    return re.sub(r"[ \t]+", " ", text)


def _decoded_blobs(text: str) -> list[str]:
    decoded: list[str] = []
    for blob in _BASE64_BLOB.findall(text)[:_MAX_BLOBS]:
        try:
            raw = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True)
            candidate = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if candidate.isprintable() or "\n" in candidate:
            decoded.append(candidate)
    return decoded


def find_injection_signals(text: str) -> list[str]:
    """Return the names of matched patterns (empty list when nothing matched)."""
    normalized = normalize(text)
    signals = [name for name, rx in INJECTION_PATTERNS.items() if rx.search(normalized)]
    for blob in _decoded_blobs(normalized):
        signals += [f"base64:{name}" for name, rx in INJECTION_PATTERNS.items() if rx.search(normalize(blob))]
    return sorted(set(signals))
