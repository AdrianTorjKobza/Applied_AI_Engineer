import pytest

from eval_harness.errors import MissingVariableError
from eval_harness.prompts import PromptLibrary
from eval_harness.sut import PromptSUT

from .conftest import make_case


def test_build_messages(settings) -> None:
    sut = PromptSUT(None, "m", PromptLibrary(settings.prompts_dir))  # type: ignore[arg-type]
    messages = sut.build_messages(make_case(inputs={"customer_message": "Where is my invoice?"}))
    assert messages[0]["role"] == "system" and "Nimbus" in messages[0]["content"]
    assert messages[1] == {"role": "user", "content": "Customer message:\nWhere is my invoice?\n"}


def test_missing_variable(settings) -> None:
    sut = PromptSUT(None, "m", PromptLibrary(settings.prompts_dir))  # type: ignore[arg-type]
    with pytest.raises(MissingVariableError):
        sut.build_messages(make_case(inputs={"other": "x"}))
