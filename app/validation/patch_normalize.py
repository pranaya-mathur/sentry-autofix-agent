"""Normalize model-produced diffs into git-applyable unified diffs."""

from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path


_FENCE_RE = re.compile(r"^```(?:diff|patch)?\s*|```$", re.MULTILINE)


def strip_markdown_fences(patch: str) -> str:
    return _FENCE_RE.sub("", patch).strip() + "\n"


def git_apply_check(workspace: Path, patch: str) -> bool:
    proc = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", "-"],
        cwd=workspace,
        input=patch,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


def normalize_candidate_patch(workspace: Path, patch: str) -> str:
    """Return a patch that `git apply` accepts, if possible."""
    cleaned = strip_markdown_fences(patch)
    if not cleaned.strip():
        return cleaned
    if not cleaned.startswith("diff --git "):
        # Ensure diff --git header when only ---/+++ present
        m = re.search(r"^--- a/(.+)$", cleaned, re.MULTILINE)
        if m:
            path = m.group(1).strip()
            cleaned = f"diff --git a/{path} b/{path}\n{cleaned}"
    if git_apply_check(workspace, cleaned):
        return cleaned

    rebuilt = _rebuild_from_hunk_lines(workspace, cleaned)
    if rebuilt and git_apply_check(workspace, rebuilt):
        return rebuilt
    return cleaned


def _rebuild_from_hunk_lines(workspace: Path, patch: str) -> str | None:
    """Rebuild a proper unified diff when hunk headers are malformed."""
    path_m = re.search(r"^\+\+\+ b/(.+)$", patch, re.MULTILINE)
    if not path_m:
        path_m = re.search(r"^--- a/(.+)$", patch, re.MULTILINE)
    if not path_m:
        return None
    rel = path_m.group(1).strip()
    fp = workspace / rel
    if not fp.is_file():
        return None
    original = fp.read_text(encoding="utf-8")

    old_lines: list[str] = []
    new_lines: list[str] = []
    for line in patch.splitlines():
        if line.startswith("--- ") or line.startswith("+++ ") or line.startswith("@@"):
            continue
        if line.startswith("diff --git"):
            continue
        if line.startswith("-"):
            old_lines.append(line[1:])
        elif line.startswith("+"):
            new_lines.append(line[1:])
        elif line.startswith(" "):
            old_lines.append(line[1:])
            new_lines.append(line[1:])

    if not old_lines and not new_lines:
        return None

    old_block = "\n".join(old_lines)
    new_block = "\n".join(new_lines)
    # Try exact substring replace first
    if old_block and old_block in original:
        updated = original.replace(old_block, new_block, 1)
    else:
        # Fallback: replace function body starting at first old line match
        if not old_lines:
            return None
        idx = original.find(old_lines[0])
        if idx < 0:
            return None
        # find end using last old line
        end = original.find(old_lines[-1], idx)
        if end < 0:
            return None
        end += len(old_lines[-1])
        updated = original[:idx] + new_block + original[end:]

    if updated == original:
        return None

    diff = difflib.unified_diff(
        original.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        fromfile=f"a/{rel}",
        tofile=f"b/{rel}",
    )
    body = "".join(diff)
    if not body.strip():
        return None
    return f"diff --git a/{rel} b/{rel}\n{body}"
