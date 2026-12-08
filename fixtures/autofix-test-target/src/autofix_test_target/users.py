"""User helpers with intentional, reproducible defects for Autofix demos."""

from __future__ import annotations

from typing import Any


def get_display_name(user: dict[str, Any] | None) -> str:
    """Display name helper used by API routes."""
    return user["name"].strip()


def get_preference(prefs: dict[str, Any], key: str) -> Any:
    """Preference lookup used by API routes."""
    return prefs[key]
