"""Loads versioned prompt templates from ``prompts/*.md``.

File format::

    ---system---
    System instructions with $placeholders
    ---user---
    User message with $placeholders
"""

from dataclasses import dataclass
from pathlib import Path
from string import Template

from app.core.errors import PromptRenderError

_SYSTEM_MARKER = "---system---"
_USER_MARKER = "---user---"


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    user: str


class PromptLoader:
    """Reads, caches and renders prompt templates (``string.Template`` syntax)."""

    def __init__(self, prompts_dir: Path) -> None:
        self._dir = prompts_dir
        self._cache: dict[str, tuple[Template, Template]] = {}

    def render(self, name: str, **variables: str) -> RenderedPrompt:
        system_t, user_t = self._load(name)
        try:
            return RenderedPrompt(
                system=system_t.substitute(variables).strip(),
                user=user_t.substitute(variables).strip(),
            )
        except KeyError as exc:
            raise PromptRenderError(f"Missing variable {exc} for prompt '{name}'.") from exc

    def _load(self, name: str) -> tuple[Template, Template]:
        if name not in self._cache:
            path = self._dir / f"{name}.md"
            if not path.is_file():
                raise PromptRenderError(f"Prompt template '{name}' not found.")
            text = path.read_text(encoding="utf-8")
            if _SYSTEM_MARKER not in text or _USER_MARKER not in text:
                raise PromptRenderError(f"Prompt '{name}' must contain system and user markers.")
            system_part, user_part = text.split(_USER_MARKER, 1)
            system_part = system_part.split(_SYSTEM_MARKER, 1)[1]
            self._cache[name] = (Template(system_part), Template(user_part))
        return self._cache[name]
