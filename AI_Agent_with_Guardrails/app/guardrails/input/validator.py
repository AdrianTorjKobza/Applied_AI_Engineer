"""Input guardrail (checkpoint 1): runs before the prompt reaches the agent.

Layers: structure -> deterministic rules (normalized + base64) -> LLM classifier.
Passing this guard does NOT make a request safe; every proposed action is still
authorized independently by the action guardrail.
"""

from app.core.errors import ClassifierError
from app.guardrails.detection import find_injection_signals
from app.guardrails.input.classifier import InjectionClassifier
from app.schemas.policy import Decision


class InputGuard:
    def __init__(self, classifier: InjectionClassifier | None, threshold: float) -> None:
        self._classifier = classifier
        self._threshold = threshold

    def check(self, prompt: str) -> Decision:
        if not prompt.strip():
            return Decision(status="deny", reason="Empty request")

        signals = find_injection_signals(prompt)
        if signals:
            return Decision(status="deny", reason=f"Potential prompt injection ({', '.join(signals)})")

        if self._classifier is not None:
            try:
                result = self._classifier.classify(prompt)
            except ClassifierError:
                # Fail closed: every request can lead to tool use.
                return Decision(status="deny", reason="Safety classifier unavailable")
            if result.verdict != "safe" and result.confidence >= self._threshold:
                return Decision(
                    status="deny",
                    reason=f"Classifier flagged {result.verdict} ({result.confidence:.2f}): {result.reason[:200]}",
                )

        return Decision(status="allow", reason="Input accepted; actions still require authorization")
