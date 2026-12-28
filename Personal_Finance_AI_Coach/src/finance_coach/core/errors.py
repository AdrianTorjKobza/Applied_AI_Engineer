"""Domain-level exceptions. They are translated into HTTP responses at the API boundary only."""


class AppError(Exception):
    """Base class for expected, user-facing application errors."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    """Requested entity does not exist."""


class ImportValidationError(AppError):
    """Uploaded statement cannot be parsed with the selected bank profile."""


class ConfigurationError(AppError):
    """A required resource (e.g. bank profile, demo file) is missing or invalid."""
