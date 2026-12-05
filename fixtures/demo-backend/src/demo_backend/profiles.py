"""Profile helpers — second file for multi-file defect scenario."""

from __future__ import annotations

from typing import Any

from demo_backend.users import format_user_label


def build_profile_card(user: dict[str, Any], title: str | None) -> str:
    label = format_user_label(user)
    # Bug: title may be None; should default
    return f"{title.upper()}::{label}"
