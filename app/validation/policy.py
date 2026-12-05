"""Minimal-change and protected-path policy enforcement."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.security.paths import match_glob, normalize_relpath


@dataclass
class RepairPolicy:
    max_source_files: int = 3
    max_source_changed_lines: int = 50
    max_new_test_files: int = 2
    max_test_changed_lines: int = 150
    max_repair_attempts: int = 2
    require_regression_test: bool = True
    require_fail_before_pass_after: bool = True
    allow_dependency_changes: bool = False
    allow_database_migrations: bool = False
    allow_refactoring: bool = False
    allow_auto_merge: bool = False
    allow_deployment: bool = False
    allow_file_deletions: bool = False
    allow_file_renames: bool = False
    allow_binary_changes: bool = False
    protected_paths: list[str] = field(default_factory=list)
    allowed_source_paths: list[str] = field(default_factory=lambda: ["src/**"])
    allowed_test_paths: list[str] = field(default_factory=lambda: ["tests/**"])
    version: str = "1"


@dataclass
class DiffStats:
    files: list[str]
    source_files: list[str]
    test_files: list[str]
    new_test_files: list[str]
    source_lines_changed: int
    test_lines_changed: int
    deleted_files: list[str]
    renamed_files: list[str]
    binary_files: list[str]
    violations: list[str]


def load_repair_policy(
    policy_dir: Path,
    *,
    allowed_source_paths: list[str] | None = None,
    allowed_test_paths: list[str] | None = None,
    overrides: dict[str, Any] | None = None,
) -> RepairPolicy:
    repair_raw: dict[str, Any] = {}
    repair_path = policy_dir / "default_repair.yaml"
    if repair_path.exists():
        repair_raw = yaml.safe_load(repair_path.read_text(encoding="utf-8")) or {}
    protected_raw: dict[str, Any] = {}
    protected_path = policy_dir / "protected_paths.yaml"
    if protected_path.exists():
        protected_raw = yaml.safe_load(protected_path.read_text(encoding="utf-8")) or {}
    data = {**repair_raw}
    if overrides:
        data.update({k: v for k, v in overrides.items() if v is not None})
    policy = RepairPolicy(
        **{
            k: v
            for k, v in data.items()
            if k in RepairPolicy.__dataclass_fields__ and k != "protected_paths"
        }
    )
    policy.protected_paths = list(protected_raw.get("protected_paths") or [])
    if allowed_source_paths:
        policy.allowed_source_paths = allowed_source_paths
    if allowed_test_paths:
        policy.allowed_test_paths = allowed_test_paths
    return policy


def _is_test_path(path: str, policy: RepairPolicy) -> bool:
    return any(match_glob(path, pat) for pat in policy.allowed_test_paths)


def _is_source_path(path: str, policy: RepairPolicy) -> bool:
    return any(match_glob(path, pat) for pat in policy.allowed_source_paths)


def _is_protected(path: str, policy: RepairPolicy) -> bool:
    return any(match_glob(path, pat) for pat in policy.protected_paths)


def analyze_unified_diff(patch: str, policy: RepairPolicy) -> DiffStats:
    files: list[str] = []
    deleted: list[str] = []
    renamed: list[str] = []
    binary: list[str] = []
    line_counts: dict[str, int] = {}
    current: str | None = None
    violations: list[str] = []

    for line in patch.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+) b/(.+)", line)
            if m:
                a, b = m.group(1), m.group(2)
                current = b
                files.append(b)
                if a != b:
                    renamed.append(f"{a}->{b}")
        elif line.startswith("deleted file mode"):
            if current:
                deleted.append(current)
        elif line.startswith("Binary files"):
            if current:
                binary.append(current)
        elif (
            current
            and (line.startswith("+") or line.startswith("-"))
            and not line.startswith("+++")
            and not line.startswith("---")
        ):
            line_counts[current] = line_counts.get(current, 0) + 1

    source_files = []
    test_files = []
    new_test_files = []
    source_lines = 0
    test_lines = 0

    for f in files:
        try:
            norm = normalize_relpath(f)
        except Exception as exc:  # noqa: BLE001
            violations.append(f"Illegal path in patch: {f} ({exc})")
            continue
        if _is_protected(norm, policy):
            violations.append(f"Protected path modified: {norm}")
            continue
        if _is_test_path(norm, policy):
            test_files.append(norm)
            test_lines += line_counts.get(f, 0)
            if "new file mode" in patch and f"b/{f}" in patch:
                new_test_files.append(norm)
        elif _is_source_path(norm, policy):
            source_files.append(norm)
            source_lines += line_counts.get(f, 0)
        else:
            violations.append(f"Path outside allowed source/test paths: {norm}")

    if deleted and not policy.allow_file_deletions:
        violations.append(f"File deletions not allowed: {deleted}")
    if renamed and not policy.allow_file_renames:
        violations.append(f"Renames not allowed: {renamed}")
    if binary and not policy.allow_binary_changes:
        violations.append(f"Binary changes not allowed: {binary}")
    if len(source_files) > policy.max_source_files:
        violations.append(
            f"Too many source files changed: {len(source_files)} > {policy.max_source_files}"
        )
    if source_lines > policy.max_source_changed_lines:
        violations.append(
            f"Too many source lines changed: {source_lines} > {policy.max_source_changed_lines}"
        )
    if len(set(new_test_files)) > policy.max_new_test_files:
        violations.append("Too many new test files")
    if test_lines > policy.max_test_changed_lines:
        violations.append(
            f"Too many test lines changed: {test_lines} > {policy.max_test_changed_lines}"
        )

    return DiffStats(
        files=files,
        source_files=source_files,
        test_files=list(set(test_files)),
        new_test_files=list(set(new_test_files)),
        source_lines_changed=source_lines,
        test_lines_changed=test_lines,
        deleted_files=deleted,
        renamed_files=renamed,
        binary_files=binary,
        violations=violations,
    )


def workspace_diff_against_base(workspace: Path, base_sha: str) -> str:
    proc = subprocess.run(
        ["git", "diff", base_sha],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout
