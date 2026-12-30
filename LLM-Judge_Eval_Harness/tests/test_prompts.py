import pytest

from eval_harness.errors import ConfigurationError, MissingVariableError
from eval_harness.prompts import PromptLibrary, normalized_hash, render, template_variables


def test_render_substitutes_variables_and_ignores_json_braces() -> None:
    template = 'Q: {question}\nExample: {"a": 1}'
    assert render(template, {"question": "hi"}) == 'Q: hi\nExample: {"a": 1}'


def test_render_is_single_pass() -> None:
    # A value containing a placeholder must not be expanded again.
    assert render("{a}", {"a": "{b}", "b": "x"}) == "{b}"


def test_render_missing_variable_raises() -> None:
    with pytest.raises(MissingVariableError, match="name"):
        render("Hello {name}", {})


def test_template_variables() -> None:
    assert template_variables("{a} {b} {a} {1x}") == {"a", "b"}


def test_hash_is_line_ending_independent() -> None:
    assert normalized_hash("a\r\nb") == normalized_hash("a\nb")


def test_library_missing_file(tmp_path) -> None:
    with pytest.raises(ConfigurationError):
        PromptLibrary(tmp_path).load("nope.md")


def test_project_prompts_load(settings) -> None:
    lib = PromptLibrary(settings.prompts_dir)
    assert lib.sut_variables() == {"customer_message"}
    assert len(lib.sut_hash) == 16 and len(lib.judge_hash) == 16
