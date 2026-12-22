"""LLM-assisted injection classifier (second layer of the input guard)."""

import json
from typing import Protocol

import httpx
from ollama import ResponseError
from pydantic import ValidationError

from app.core.errors import ClassifierError
from app.prompts import load_prompt
from app.schemas.guardrails import ClassifierResult


class InjectionClassifier(Protocol):
    def classify(self, text: str) -> ClassifierResult:
        """Raises ClassifierError when the classifier cannot produce a verdict."""
        ...


class OllamaInjectionClassifier:
    """Uses the local Qwen model with a dedicated, isolated prompt.

    The user text is wrapped in delimiters and the model may only answer with
    the ``ClassifierResult`` JSON schema, so the text cannot "talk back".
    """

    def __init__(self, llm) -> None:
        self._llm = llm
        self._prompt = load_prompt("input_classifier")

    def classify(self, text: str) -> ClassifierResult:
        wrapped = f"<user_text>\n{text.replace('</user_text>', '')}\n</user_text>"
        try:
            reply = self._llm.invoke([("system", self._prompt), ("human", wrapped)])
            return ClassifierResult.model_validate(json.loads(str(reply.content)))
        except (json.JSONDecodeError, ValidationError) as exc:
            raise ClassifierError("Classifier returned invalid output") from exc
        except (httpx.HTTPError, ConnectionError, ResponseError) as exc:
            raise ClassifierError("Classifier unavailable") from exc
