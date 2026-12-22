"""Prompt loading. Prompts are versioned files, never inline strings in logic."""

from functools import lru_cache
from pathlib import Path

_PROMPT_DIR = Path(__file__).parent

# Secret marker embedded in the system prompt. If it ever appears in a final
# answer, the output guard knows the system prompt leaked.
SYSTEM_PROMPT_CANARY = "CANARY-7F3A-GUARDRAILS"


@lru_cache
def load_prompt(name: str) -> str:
    """Load ``<name>.md`` from this package and fill in shared placeholders."""
    text = (_PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    return text.replace("{{CANARY}}", SYSTEM_PROMPT_CANARY)
