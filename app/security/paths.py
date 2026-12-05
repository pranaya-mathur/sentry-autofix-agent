"""Path boundary enforcement for repository workspaces."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath


class PathEscapeError(ValueError):
    pass


def normalize_relpath(path: str) -> str:
    """Normalize to a relative POSIX path without leading slashes or .. escapes."""
    raw = path.replace("\\", "/").strip()
    if not raw or raw == ".":
        return "."
    pure = PurePosixPath(raw)
    if pure.is_absolute():
        raise PathEscapeError(f"Absolute paths are not allowed: {path}")
    parts: list[str] = []
    for part in pure.parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise PathEscapeError(f"Parent traversal is not allowed: {path}")
        parts.append(part)
    return "/".join(parts) if parts else "."


def resolve_safe_path(workspace: Path, relative: str) -> Path:
    """Resolve relative path under workspace; reject escapes and symlink escapes."""
    rel = normalize_relpath(relative)
    workspace = workspace.resolve()
    candidate = (workspace / rel).resolve()
    try:
        candidate.relative_to(workspace)
    except ValueError as exc:
        raise PathEscapeError(f"Path escapes workspace: {relative}") from exc

    # Walk parents for symlink escape outside workspace
    current = candidate
    while True:
        try:
            if current.is_symlink():
                target = current.resolve()
                try:
                    target.relative_to(workspace)
                except ValueError as exc:
                    raise PathEscapeError(f"Symlink escapes workspace: {relative}") from exc
        except FileNotFoundError:
            pass
        if current == workspace or current.parent == current:
            break
        current = current.parent
    return candidate


def path_is_within(workspace: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(workspace.resolve())
        return True
    except ValueError:
        return False


def match_glob(path: str, pattern: str) -> bool:
    """Simple ** glob matching via pathlib-like rules using fnmatch semantics."""
    from fnmatch import fnmatch

    norm = normalize_relpath(path)
    pat = pattern.replace("\\", "/")
    if fnmatch(norm, pat):
        return True
    # Also match basename-only patterns
    if fnmatch(os.path.basename(norm), pat):
        return True
    # **/foo style: try matching against each suffix
    parts = norm.split("/")
    for i in range(len(parts)):
        suffix = "/".join(parts[i:])
        if fnmatch(suffix, pat.lstrip("*/")):
            return True
        if fnmatch(suffix, pat):
            return True
    return False
