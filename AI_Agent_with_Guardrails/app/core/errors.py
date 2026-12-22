"""Domain exceptions.

Services raise these; only the API layer translates them into HTTP responses.
"""


class AgentGuardrailsError(Exception):
    """Base class for all application errors."""


class PlannerError(AgentGuardrailsError):
    """The LLM was unreachable or returned output that failed validation."""


class ClassifierError(AgentGuardrailsError):
    """The input safety classifier was unreachable or returned invalid output."""


class ToolExecutionError(AgentGuardrailsError):
    """A tool failed or timed out while executing an authorized action."""


class ApprovalNotFoundError(AgentGuardrailsError):
    """The approval is unknown, already decided, or expired."""


class RateLimitExceededError(AgentGuardrailsError):
    """The caller sent too many requests in the current window."""
