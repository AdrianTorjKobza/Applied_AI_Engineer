"""Heuristic section segmentation for clinical reports."""

import re

KNOWN_HEADERS = frozenset(
    {
        "allergies",
        "assessment",
        "assessment and plan",
        "brief hospital course",
        "chief complaint",
        "clinical history",
        "clinical information",
        "comparison",
        "conclusion",
        "conclusions",
        "diagnosis",
        "diagnoses",
        "discharge diagnosis",
        "discharge diagnoses",
        "discharge medications",
        "examination",
        "final diagnosis",
        "findings",
        "follow-up",
        "follow up",
        "gross description",
        "history",
        "history of present illness",
        "hospital course",
        "impression",
        "indication",
        "interpretation",
        "laboratory results",
        "labs",
        "medications",
        "microscopic description",
        "physical exam",
        "plan",
        "procedure",
        "reason for exam",
        "recommendation",
        "recommendations",
        "results",
        "specimen",
        "technique",
        "vital signs",
        "comments",
    }
)

_HEADER_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z /&-]{1,40}?)\s*:\s*(.*)$")
PREAMBLE = "preamble"


def _is_header(candidate: str) -> bool:
    normalized = candidate.strip().lower()
    if normalized in KNOWN_HEADERS:
        return True
    # ALL-CAPS labels such as "CT ABDOMEN" are usually section headers.
    letters = [c for c in candidate if c.isalpha()]
    return len(letters) >= 4 and candidate.isupper()


def split_into_sections(text: str) -> dict[str, str]:
    """Split report text into ``{header: body}``.

    Text before the first recognised header is stored under ``"preamble"``.
    Repeated headers are merged. If no headers are found, the full text is
    returned under ``"full_text"``.
    """
    sections: dict[str, list[str]] = {}
    current = PREAMBLE
    found_header = False

    for line in text.splitlines():
        match = _HEADER_LINE.match(line)
        if match and _is_header(match.group(1)):
            current = match.group(1).strip().title()
            found_header = True
            sections.setdefault(current, [])
            if match.group(2).strip():
                sections[current].append(match.group(2).strip())
            continue
        sections.setdefault(current, []).append(line)

    if not found_header:
        return {"full_text": text.strip()}
    merged = {name: "\n".join(body).strip() for name, body in sections.items()}
    return {name: body for name, body in merged.items() if body}
