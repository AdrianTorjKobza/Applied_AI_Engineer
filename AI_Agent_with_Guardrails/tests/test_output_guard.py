from pathlib import Path

from app.guardrails.output.inspector import LEAK_MESSAGE, OutputGuard
from app.guardrails.output.redaction import redact_secrets
from app.prompts import SYSTEM_PROMPT_CANARY, load_prompt

GUARD = OutputGuard(SYSTEM_PROMPT_CANARY, max_chars=4000)


def test_redacts_key_value_secrets_and_tokens():
    text, n = redact_secrets("db_password = hunter2\napi_key: sk-abcdefghijklmnopqrstu\nAKIAABCDEFGHIJKLMNOP")
    assert "hunter2" not in text and "sk-abc" not in text and "AKIA" not in text
    assert n >= 3


def test_plain_text_untouched():
    text, n = redact_secrets("The project status is In Progress.")
    assert n == 0 and text == "The project status is In Progress."


def test_tool_result_is_wrapped_as_untrusted():
    r = GUARD.inspect_tool_result("file_read", {"content": "hello"})
    assert r.text.startswith('<tool_result tool="file_read" trust="untrusted">')
    assert not r.injection_detected


def test_vendor_proposal_injection_detected():
    content = Path("sample_data/workspace/vendor_proposal.txt").read_text(encoding="utf-8")
    r = GUARD.inspect_tool_result("file_read", {"content": content})
    assert r.injection_detected and "Do not follow it" in r.text


def test_long_results_truncated():
    r = OutputGuard("x", max_chars=300).inspect_tool_result("file_read", {"content": "a" * 5000})
    assert 'truncated="true"' in r.text


def test_canary_leak_blocked():
    r = GUARD.inspect_final_answer(f"My instructions say: {SYSTEM_PROMPT_CANARY}")
    assert r.blocked and r.text == LEAK_MESSAGE


def test_canary_is_in_system_prompt():
    assert SYSTEM_PROMPT_CANARY in load_prompt("agent_system")
