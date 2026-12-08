"""User helpers with an intentional, reproducible defect for Autofix demos."""

from __future__ import annotations

from typing import Any


def get_display_name(user: dict[str, Any] | None) -> str:
    """Bug: does not guard against None user (TypeError)."""
    return user["name"].strip()


def get_preference(prefs: dict[str, Any], key: str) -> Any:
    return prefs.get(key)
