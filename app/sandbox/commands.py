"""Resolve command templates for execution adapters."""

from __future__ import annotations

import sys


def resolve_command(command: list[str]) -> list[str]:
    """Replace {python} with the current interpreter path."""
    return [sys.executable if part == "{python}" else part for part in command]
