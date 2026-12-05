"""External repository mapping configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class SentryRepoMapping(BaseModel):
    organization: str
    project: str
    environments: list[str] = Field(default_factory=lambda: ["production"])


class GitHubRepoMapping(BaseModel):
    owner: str
    repository: str
    target_branch: str = "main"
    reviewers: list[str] = Field(default_factory=list)


class LocalRepoMapping(BaseModel):
    path: str


class ExecutionConfig(BaseModel):
    language: str = "python"
    test_commands: list[list[str]] = Field(
        default_factory=lambda: [["python", "-m", "pytest", "-q"]]
    )
    lint_commands: list[list[str]] = Field(default_factory=list)
    allowed_source_paths: list[str] = Field(default_factory=lambda: ["src/**"])
    allowed_test_paths: list[str] = Field(default_factory=lambda: ["tests/**"])


class RepoPolicyOverrides(BaseModel):
    max_source_files: int | None = None
    max_source_changed_lines: int | None = None


class RepositoryConfig(BaseModel):
    id: str
    sentry: SentryRepoMapping
    github: GitHubRepoMapping
    local: LocalRepoMapping | None = None
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    policy: RepoPolicyOverrides = Field(default_factory=RepoPolicyOverrides)
    release_mappings: dict[str, str] = Field(default_factory=dict)


class RepositoryConfigFile(BaseModel):
    repositories: list[RepositoryConfig]


def load_repository_config(path: Path | str) -> list[RepositoryConfig]:
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Repository config not found: {config_path}")
    raw: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    parsed = RepositoryConfigFile.model_validate(raw)
    return parsed.repositories


def resolve_repository(
    repos: list[RepositoryConfig],
    *,
    organization: str,
    project: str,
) -> RepositoryConfig | None:
    matches = [
        r for r in repos if r.sentry.organization == organization and r.sentry.project == project
    ]
    if len(matches) == 1:
        return matches[0]
    return None  # zero or ambiguous — caller must escalate
