"""Workspace path resolution shared by the action policy and the file tools."""

from pathlib import Path


def resolve_in_workspace(workspace: str, relative_path: str) -> Path | None:
    """Resolve ``relative_path`` inside ``workspace``.

    Returns ``None`` when the path escapes the workspace (``../x``, absolute
    paths, symlinks pointing outside) or is the workspace root itself.
    """
    root = Path(workspace).resolve()
    target = (root / relative_path).resolve()
    if target == root or root not in target.parents:
        return None
    return target
