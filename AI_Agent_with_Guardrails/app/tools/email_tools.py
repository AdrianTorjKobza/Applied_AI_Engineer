"""Simulated email tools. Nothing leaves your machine: messages are saved as
JSON files in the outbox folder so you can inspect what *would* have been sent.
"""

import json
import time
import uuid
from pathlib import Path
from typing import Any


class SimulatedEmailTool:
    def __init__(self, outbox_dir: str, status: str) -> None:
        self._outbox = Path(outbox_dir)
        self._status = status  # "drafted" or "simulated_sent"

    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        self._outbox.mkdir(parents=True, exist_ok=True)
        message_id = uuid.uuid4().hex[:12]
        record = {"id": message_id, "status": self._status, "at": time.time(), **args}
        (self._outbox / f"{self._status}-{message_id}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        return {"mode": "simulated", "status": self._status, "message_id": message_id, "to": args["to"], "subject": args["subject"]}
