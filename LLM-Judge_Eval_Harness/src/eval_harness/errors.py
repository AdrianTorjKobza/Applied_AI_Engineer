"""Domain exceptions. Anything derived from ``HarnessError`` is an expected failure."""


class HarnessError(Exception):
    """Base class for all expected harness failures."""


class ConfigurationError(HarnessError):
    """Invalid dataset, prompt files, baseline or settings."""


class DatasetError(ConfigurationError):
    """The golden dataset is missing or invalid."""


class MissingVariableError(ConfigurationError):
    """A prompt template references a variable the case does not supply."""


class OllamaError(HarnessError):
    """Base class for Ollama failures."""


class OllamaUnavailableError(OllamaError):
    """Ollama could not be reached or kept failing after all retries."""


class OllamaRequestError(OllamaError):
    """Ollama rejected the request permanently (4xx), e.g. model not pulled."""


class OllamaResponseError(OllamaError):
    """Ollama returned a response with an unexpected shape."""


class JudgeOutputError(HarnessError):
    """The judge returned output that failed schema validation."""


class PreflightError(HarnessError):
    """Pre-run checks failed, e.g. a required model is not available."""
