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

    headed = _rebuild_new_file_sections(_add_missing_file_headers(cleaned))
    if git_apply_check(workspace, headed):
        return headed
    canonical = _canonicalize_with_recount(workspace, headed)
    if canonical and git_apply_check(workspace, canonical):
        return canonical

    if len(_split_sections(cleaned)) > 1:
        # The single-file rebuild below would silently drop the other files.
        import logging

        logging.getLogger(__name__).warning("multi-file patch could not be normalized:\n%s", cleaned[:4000])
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


def _add_missing_file_headers(patch: str) -> str:
    """Insert ---/+++ lines for `diff --git` sections that jump straight to a hunk."""
    out: list[str] = []
    lines = patch.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        m = re.match(r"^diff --git a/(\S+) b/(\S+)$", line)
        if m:
            j = i + 1
            meta: list[str] = []
            while j < len(lines) and not lines[j].startswith(("@@", "diff --git ", "--- ")):
                meta.append(lines[j])
                j += 1
            out.extend(meta)
            if j < len(lines) and lines[j].startswith("@@"):
                is_new = any(x.startswith("new file mode") for x in meta)
                out.append("--- /dev/null" if is_new else f"--- a/{m.group(1)}")
                out.append(f"+++ b/{m.group(2)}")
            i = j
            continue
        i += 1
    return "\n".join(out) + "\n"


def _canonicalize_with_recount(workspace: Path, patch: str) -> str | None:
    """Apply with --recount to a throwaway index and re-emit a canonical diff.

    The working tree is never touched; only a temporary index file is used.
    """
    import os
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def git(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["git", *args], cwd=workspace, input=stdin, env=env,
                capture_output=True, text=True, check=False,
            )

        if git("read-tree", "HEAD").returncode != 0:
            return None
        if git("apply", "--cached", "--recount", "--whitespace=nowarn", "-", stdin=patch).returncode != 0:
            return None
        diff = git("diff", "--cached", "--no-color", "HEAD")
        if diff.returncode != 0 or not diff.stdout.strip():
            return None
        if _change_line_count(diff.stdout) != _change_line_count(patch):
            # --recount silently dropped lines (e.g. content missing +/- prefixes): reject.
            return None
        return diff.stdout


def _change_line_count(patch: str) -> int:
    return sum(
        1 for ln in patch.splitlines()
        if (ln.startswith("+") and not ln.startswith("+++"))
        or (ln.startswith("-") and not ln.startswith("---"))
    )


def extract_file_sections(patch: str, paths: set[str]) -> str:
    """Return only the `diff --git` sections whose b/ path is in `paths`."""
    out: list[str] = []
    keep = False
    for ln in patch.splitlines():
        m = re.match(r"^diff --git a/\S+ b/(\S+)$", ln)
        if m:
            keep = m.group(1) in paths
        if keep:
            out.append(ln)
    return ("\n".join(out) + "\n") if out else ""


def _split_sections(patch: str) -> list[list[str]]:
    sections: list[list[str]] = []
    for ln in patch.splitlines():
        if ln.startswith("diff --git ") or not sections:
            sections.append([])
        sections[-1].append(ln)
    return [sec for sec in sections if any(x.startswith("diff --git ") for x in sec)]


def _rebuild_new_file_sections(patch: str) -> str:
    """Re-emit `new file` sections from their content so bad counts/prefixes can't break them."""
    out: list[str] = []
    for sec in _split_sections(patch):
        if not any(x.startswith("--- /dev/null") for x in sec):
            out.extend(sec)
            continue
        header: list[str] = []
        body: list[str] = []
        in_body = False
        for ln in sec:
            if not in_body and ln.startswith("@@"):
                in_body = True
                continue
            if in_body:
                if ln.startswith("@@"):
                    continue
                body.append(ln[1:] if ln.startswith("+") else ln)
            else:
                header.append(ln)
        while body and not body[-1].strip():
            body.pop()
        if not body:
            out.extend(sec)
            continue
        out.extend(header)
        out.append(f"@@ -0,0 +1,{len(body)} @@")
        out.extend("+" + b for b in body)
    return "\n".join(out) + "\n"
