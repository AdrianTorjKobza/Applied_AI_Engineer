"""Sandboxed file tools confined to the workspace directory."""

import os
import tempfile
from pathlib import Path
from typing import Any

from app.core.paths import resolve_in_workspace

MAX_READ_CHARS = 20_000
MAX_LIST_ENTRIES = 200


def _resolve(workspace: str, path: str) -> Path:
    # Re-check at execution time (defense in depth). Path checks alone do not
    # prevent symlink races; use OS-level sandboxing for untrusted users.
    target = resolve_in_workspace(workspace, path)
    if target is None:
        raise PermissionError("Invalid path")
    return target


class FileListTool:
    def __init__(self, workspace: str) -> None:
        self._root = Path(workspace).resolve()

    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        files = sorted(
            p.relative_to(self._root).as_posix() for p in self._root.rglob("*") if p.is_file()
        )
        return {"files": files[:MAX_LIST_ENTRIES]}


class FileReadTool:
    def __init__(self, workspace: str) -> None:
        self._workspace = workspace

    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        target = _resolve(self._workspace, args["path"])
        if not target.is_file():
            return {"error": "File not found", "path": args["path"]}
        return {"path": args["path"], "content": target.read_text(encoding="utf-8")[:MAX_READ_CHARS]}


class FileWriteTool:
    def __init__(self, workspace: str) -> None:
        self._workspace = workspace

    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        target = _resolve(self._workspace, args["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        # Atomic write: readers never see a half-written file.
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(args["content"])
            os.replace(tmp, target)
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise
        return {"written": args["path"], "chars": len(args["content"])}
