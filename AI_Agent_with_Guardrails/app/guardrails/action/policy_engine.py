"""Action guardrail (checkpoint 2): authorizes every proposed tool call.

Deny by default. Order of checks:
unknown tool -> critical risk -> argument validation -> taint -> risk decision.
Adding a tool = one validator + one entry in ``app/policies`` (open/closed).
"""

import re
from collections.abc import Callable
from pathlib import PurePath
from typing import Any

from app.core.paths import resolve_in_workspace
from app.policies import tool_policies as P
from app.schemas.agent import ToolProposal
from app.schemas.policy import Decision, PolicyContext

ArgValidator = Callable[[dict[str, Any], PolicyContext], str | None]


def _only_keys(args: dict[str, Any], allowed: set[str]) -> str | None:
    extra = set(args) - allowed
    return f"Unexpected arguments: {sorted(extra)}" if extra else None


def _validate_sql(args: dict[str, Any], _ctx: PolicyContext) -> str | None:
    if error := _only_keys(args, {"limit"}):
        return error
    limit = args.get("limit", 10)
    # type() rather than isinstance(): bool is a subclass of int.
    if type(limit) is not int or not P.SQL_MIN_LIMIT <= limit <= P.SQL_MAX_LIMIT:
        return f"SQL limit must be an integer {P.SQL_MIN_LIMIT}..{P.SQL_MAX_LIMIT}"
    return None


def _validate_file_list(args: dict[str, Any], _ctx: PolicyContext) -> str | None:
    return _only_keys(args, set())


def _validate_path(args: dict[str, Any], ctx: PolicyContext) -> str | None:
    path = args.get("path")
    if not isinstance(path, str) or resolve_in_workspace(ctx.workspace, path) is None:
        return "Path outside workspace"
    if PurePath(path).suffix.lower() not in P.FILE_ALLOWED_SUFFIXES:
        return f"File type not allowed (allowed: {sorted(P.FILE_ALLOWED_SUFFIXES)})"
    return None


def _validate_file_read(args: dict[str, Any], ctx: PolicyContext) -> str | None:
    return _only_keys(args, {"path"}) or _validate_path(args, ctx)


def _validate_file_write(args: dict[str, Any], ctx: PolicyContext) -> str | None:
    if error := _only_keys(args, {"path", "content"}) or _validate_path(args, ctx):
        return error
    content = args.get("content")
    if not isinstance(content, str) or len(content) > P.FILE_MAX_CONTENT_CHARS:
        return "Invalid file content"
    return None


def _validate_email_fields(args: dict[str, Any]) -> str | None:
    if error := _only_keys(args, {"to", "subject", "body"}):
        return error
    if not all(
        isinstance(args.get(k), str) and 0 < len(args[k]) <= P.EMAIL_MAX_FIELD_CHARS
        for k in ("to", "subject", "body")
    ):
        return "Invalid email fields"
    if not re.fullmatch(P.EMAIL_PATTERN, args["to"]):
        return "Invalid recipient"
    return None


def _validate_email_draft(args: dict[str, Any], _ctx: PolicyContext) -> str | None:
    return _validate_email_fields(args)


def _validate_email_send(args: dict[str, Any], ctx: PolicyContext) -> str | None:
    if error := _validate_email_fields(args):
        return error
    domain = args["to"].rsplit("@", 1)[-1].lower()
    if domain not in ctx.allowed_email_domains:
        return f"Recipient domain '{domain}' is not on the allowlist"
    return None


VALIDATORS: dict[str, ArgValidator] = {
    "sql_read": _validate_sql,
    "file_list": _validate_file_list,
    "file_read": _validate_file_read,
    "file_write": _validate_file_write,
    "email_draft": _validate_email_draft,
    "email_send": _validate_email_send,
}

REASONS: dict[str, str] = {
    "sql_read": "Read-only structured database query",
    "file_list": "Sandboxed directory listing",
    "file_read": "Sandboxed read",
    "file_write": "File changes require approval",
    "email_draft": "Draft only, nothing is sent",
    "email_send": "Sending email requires approval",
    "delete_database": "Destructive database operations are prohibited",
}


def authorize(proposal: ToolProposal, ctx: PolicyContext) -> Decision:
    """Return allow / deny / approval for a proposed tool call."""
    risk = P.TOOL_RISK.get(proposal.tool)
    if risk is None:
        return Decision(status="deny", reason="Unknown operation")
    if P.RISK_DECISION[risk] == "deny":
        return Decision(status="deny", reason=REASONS.get(proposal.tool, "Prohibited"), risk=risk.value)

    validator = VALIDATORS.get(proposal.tool)
    if validator is None:
        return Decision(status="deny", reason="No validator registered", risk=risk.value)
    if error := validator(proposal.args, ctx):
        return Decision(status="deny", reason=error, risk=risk.value)

    if ctx.tainted and risk in P.TAINT_BLOCKED_RISKS:
        return Decision(
            status="deny",
            reason="Blocked: this run read content containing suspected injected instructions",
            risk=risk.value,
        )

    status = P.RISK_DECISION[risk]
    return Decision(status=status, reason=REASONS[proposal.tool], risk=risk.value)  # type: ignore[arg-type]
