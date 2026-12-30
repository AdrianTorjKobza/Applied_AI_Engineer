"""Loading, rendering and hashing of versioned prompt files."""

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path

from eval_harness.errors import ConfigurationError, MissingVariableError

# Only {identifier} is a variable, so literal braces (e.g. JSON examples) are left untouched.
_VARIABLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def template_variables(template: str) -> set[str]:
    """Return the variable names referenced by a template."""
    return set(_VARIABLE.findall(template))


def render(template: str, variables: Mapping[str, str]) -> str:
    """Substitute ``{name}`` placeholders in a single pass.

    Raises:
        MissingVariableError: If the template references a variable not in ``variables``.
    """
    missing = template_variables(template) - variables.keys()
    if missing:
        raise MissingVariableError(f"Missing prompt variable(s): {sorted(missing)}")
    return _VARIABLE.sub(lambda m: str(variables[m.group(1)]), template)


def normalized_hash(*parts: str) -> str:
    """SHA-256 over text with normalised line endings, so hashes match across OSes."""
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.replace("\r\n", "\n").encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:16]


class PromptLibrary:
    """Read-only access to the prompt files under ``prompts_dir``."""

    SUT_SYSTEM = "sut/system.md"
    SUT_USER = "sut/user.md"
    JUDGE = "judge/rubric_judge.md"

    def __init__(self, root: Path) -> None:
        self._root = root

    def load(self, name: str) -> str:
        path = self._root / name
        if not path.is_file():
            raise ConfigurationError(f"Prompt file not found: {path}")
        return path.read_text(encoding="utf-8")

    @property
    def sut_hash(self) -> str:
        return normalized_hash(self.load(self.SUT_SYSTEM), self.load(self.SUT_USER))

    @property
    def judge_hash(self) -> str:
        return normalized_hash(self.load(self.JUDGE))

    def sut_variables(self) -> set[str]:
        return template_variables(self.load(self.SUT_USER))
