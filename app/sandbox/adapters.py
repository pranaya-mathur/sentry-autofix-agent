"""Language execution adapters for sandbox test/lint commands."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class LanguageAdapter:
    language: str
    default_test_commands: list[list[str]]
    default_lint_commands: list[list[str]]


PYTHON_ADAPTER = LanguageAdapter(
    language="python",
    default_test_commands=[["{python}", "-m", "pytest", "-q"]],
    default_lint_commands=[["{python}", "-m", "compileall", "-q", "src"]],
)

TYPESCRIPT_ADAPTER = LanguageAdapter(
    language="typescript",
    default_test_commands=[["npm", "test", "--silent"]],
    default_lint_commands=[["npx", "tsc", "--noEmit"]],
)


def get_adapter(language: str) -> LanguageAdapter:
    if language.lower() in {"typescript", "ts", "javascript", "js"}:
        return TYPESCRIPT_ADAPTER
    return PYTHON_ADAPTER
