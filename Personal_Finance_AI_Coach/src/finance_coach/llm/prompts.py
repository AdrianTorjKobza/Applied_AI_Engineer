"""Versioned prompt templates stored as Markdown/Jinja2 files under ``finance_coach/prompts``."""

from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

_PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


class PromptLibrary:
    """Renders prompt templates. ``StrictUndefined`` makes missing variables fail loudly in tests."""

    def __init__(self, directory: Path = _PROMPT_DIR) -> None:
        self._env = Environment(
            loader=FileSystemLoader(directory),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
            autoescape=False,  # plain-text prompts, never rendered as HTML
        )

    def render(self, name: str, **context: Any) -> str:
        """Render ``<name>.md`` with ``context``."""
        return self._env.get_template(f"{name}.md").render(**context).strip()


@lru_cache
def get_prompts() -> PromptLibrary:
    """Return a cached prompt library."""
    return PromptLibrary()
