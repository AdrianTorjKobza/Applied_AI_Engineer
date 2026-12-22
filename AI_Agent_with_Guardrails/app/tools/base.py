"""Tool interface. Adapters execute; they never decide whether they are allowed to."""

from typing import Any, Protocol


class Tool(Protocol):
    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        ...
