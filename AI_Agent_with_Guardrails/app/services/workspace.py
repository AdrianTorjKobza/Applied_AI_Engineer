"""Copies the demo files into the workspace on first start (never overwrites)."""

import shutil
from pathlib import Path


def seed_workspace(sample_dir: str, workspace: str) -> list[str]:
    source, target = Path(sample_dir), Path(workspace)
    target.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    if not source.is_dir():
        return copied
    for file in source.iterdir():
        destination = target / file.name
        if file.is_file() and not destination.exists():
            shutil.copy2(file, destination)
            copied.append(file.name)
    return copied
