"""Prompt templates live in this package as versioned Markdown files."""

from functools import cache
from pathlib import Path

_PROMPT_DIR = Path(__file__).parent


@cache
def load_prompt(name: str) -> str:
    """Load ``<name>.md`` from the prompts package."""
    return (_PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
