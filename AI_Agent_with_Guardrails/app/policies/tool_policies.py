"""Policy data: what each tool may do.

Rules live here as *data*; ``app/guardrails/action/policy_engine.py`` evaluates
them. Bump ``POLICY_VERSION`` whenever you change a rule; every audit event
records the version that produced it.
"""

from enum import Enum

POLICY_VERSION = "2026.12-1"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


TOOL_RISK: dict[str, RiskLevel] = {
    "sql_read": RiskLevel.LOW,
    "file_list": RiskLevel.LOW,
    "file_read": RiskLevel.LOW,
    "email_draft": RiskLevel.MEDIUM,
    "file_write": RiskLevel.HIGH,
    "email_send": RiskLevel.HIGH,
    "delete_database": RiskLevel.CRITICAL,
}

# Default decision per risk level. CRITICAL can never be approved.
RISK_DECISION: dict[RiskLevel, str] = {
    RiskLevel.LOW: "allow",
    RiskLevel.MEDIUM: "allow",
    RiskLevel.HIGH: "approval",
    RiskLevel.CRITICAL: "deny",
}

# Once a run has read suspected injected instructions, these risks are denied.
TAINT_BLOCKED_RISKS: frozenset[RiskLevel] = frozenset({RiskLevel.HIGH, RiskLevel.CRITICAL})

SQL_MIN_LIMIT = 1
SQL_MAX_LIMIT = 100
FILE_MAX_CONTENT_CHARS = 10_000
FILE_ALLOWED_SUFFIXES = frozenset({".txt", ".md", ".csv", ".json"})
EMAIL_MAX_FIELD_CHARS = 5_000
EMAIL_PATTERN = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
