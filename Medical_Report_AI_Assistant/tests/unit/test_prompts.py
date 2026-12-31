from pathlib import Path

import pytest

from app.core.errors import PromptRenderError
from app.llm.prompt_loader import PromptLoader

EXPECTED_VARIABLES = {
    "classify": {"report_excerpt"},
    "extract_findings": {"report_type", "report_text", "section_name", "retry_feedback", "max_findings"},
    "summarize": {"report_type", "critical_flags", "findings", "variation_hint"},
    "draft_note": {"report_type", "summary", "findings", "critical_flags", "report_text"},
}


@pytest.mark.parametrize("name", sorted(EXPECTED_VARIABLES))
def test_all_prompts_render(prompts: PromptLoader, name: str) -> None:
    rendered = prompts.render(name, **{v: f"<{v}>" for v in EXPECTED_VARIABLES[name]})
    assert rendered.system and rendered.user
    assert "$" not in rendered.system + rendered.user


def test_missing_variable_raises(prompts: PromptLoader) -> None:
    with pytest.raises(PromptRenderError, match="Missing variable"):
        prompts.render("classify")


def test_unknown_prompt_raises(tmp_path: Path) -> None:
    with pytest.raises(PromptRenderError, match="not found"):
        PromptLoader(tmp_path).render("nope")
