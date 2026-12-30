"""The system under test: the versioned prompt plus the SUT model."""

from eval_harness.clients.ollama import OllamaClient
from eval_harness.prompts import PromptLibrary, render
from eval_harness.schemas import GoldenCase


class PromptSUT:
    """Renders the prompt templates for a case and generates an answer."""

    def __init__(self, client: OllamaClient, model: str, prompts: PromptLibrary) -> None:
        self._client = client
        self._model = model
        self._system = prompts.load(PromptLibrary.SUT_SYSTEM)
        self._user = prompts.load(PromptLibrary.SUT_USER)

    def build_messages(self, case: GoldenCase) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": self._system},
            {"role": "user", "content": render(self._user, case.inputs)},
        ]

    async def generate(self, case: GoldenCase) -> str:
        return await self._client.chat(self._model, self.build_messages(case))
