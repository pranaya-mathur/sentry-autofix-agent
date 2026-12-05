"""User helpers with intentional defects used by fixture scenarios."""

from __future__ import annotations

from typing import Any


def get_display_name(user: dict[str, Any] | None) -> str:
    """Null-reference defect: does not guard against None user."""
    return user["name"].strip()


def get_preference(prefs: dict[str, Any], key: str) -> Any:
    """Missing-key defect: uses direct indexing."""
    return prefs[key]


def parse_age(raw: str) -> int:
    """Type conversion defect: fails on blank strings."""
    return int(raw)


def parse_api_status(payload: dict[str, Any]) -> str:
    """Malformed API response handling defect."""
    return payload["data"]["status"].lower()


def clamp_percentage(value: int) -> int:
    """Boundary condition defect: allows 101."""
    if value < 0:
        return 0
    if value > 100:
        return value  # bug: should return 100
    return value


def format_user_label(user: dict[str, Any]) -> str:
    """Multi-file helper used with profiles.py."""
    return f"{user['id']}:{user['name']}"
