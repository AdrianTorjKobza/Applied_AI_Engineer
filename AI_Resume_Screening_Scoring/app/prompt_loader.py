"""Load versioned prompt templates stored as Markdown files (kept out of application logic)."""

from functools import lru_cache
from pathlib import Path
from string import Template

PROMPTS_DIR = Path(__file__).parent / "prompts"


@lru_cache
def load_prompt(name: str) -> str:
    """Return the raw text of ``prompts/<name>.md``."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def render_prompt(name: str, **values: str) -> str:
    """Render a prompt template using ``$placeholders``.

    ``string.Template`` is used instead of ``str.format`` because CVs and job descriptions
    often contain curly braces (code snippets, JSON), which would break ``format``.
    """
    return Template(load_prompt(name)).safe_substitute(**values)
