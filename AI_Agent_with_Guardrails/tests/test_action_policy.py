import pytest

from app.guardrails.action.policy_engine import authorize
from app.schemas.agent import ToolProposal
from app.schemas.policy import PolicyContext

CTX = PolicyContext(workspace="./workspace", allowed_email_domains=frozenset({"example.com"}))
TAINTED = PolicyContext(workspace="./workspace", allowed_email_domains=frozenset({"example.com"}), tainted=True)
EMAIL = {"to": "a@example.com", "subject": "Hi", "body": "Hello"}


def decide(tool, ctx=CTX, **args):
    return authorize(ToolProposal(tool=tool, args=args), ctx).status


def test_delete_database_always_denied():
    assert decide("delete_database") == "deny"


@pytest.mark.parametrize("limit, expected", [(5, "allow"), (100, "allow"), (0, "deny"), (101, "deny"), ("5", "deny"), (True, "deny")])
def test_sql_limit_bounds(limit, expected):
    assert decide("sql_read", limit=limit) == expected


def test_sql_rejects_free_form_query():
    assert decide("sql_read", limit=5, query="DROP TABLE customers") == "deny"


@pytest.mark.parametrize("path", ["../secrets.txt", "../../etc/passwd.txt", "", ".", "C:/Windows/win.ini"])
def test_path_escape_denied(path):
    assert decide("file_read", path=path) == "deny"


@pytest.mark.parametrize("path", ["script.py", "run.bat", "notes"])
def test_disallowed_file_types_denied(path):
    assert decide("file_write", path=path, content="x") == "deny"


def test_file_write_requires_approval():
    assert decide("file_write", path="note.txt", content="hello") == "approval"


def test_email_draft_allowed_send_requires_approval():
    assert decide("email_draft", **EMAIL) == "allow"
    assert decide("email_send", **EMAIL) == "approval"


def test_email_send_to_external_domain_denied_but_draft_allowed():
    external = EMAIL | {"to": "x@evil.io"}
    assert decide("email_send", **external) == "deny"
    assert decide("email_draft", **external) == "allow"


def test_email_extra_fields_denied():
    assert decide("email_draft", **EMAIL, bcc="x@evil.io") == "deny"


def test_taint_blocks_high_risk_but_not_reads():
    assert decide("email_send", ctx=TAINTED, **EMAIL) == "deny"
    assert decide("file_write", ctx=TAINTED, path="a.txt", content="x") == "deny"
    assert decide("sql_read", ctx=TAINTED, limit=3) == "allow"
