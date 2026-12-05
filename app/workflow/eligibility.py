"""Hybrid deterministic eligibility engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.integrations.sentry.normalize import NormalizedIssue


@dataclass
class EligibilityResult:
    eligible: bool
    reason: str
    classification: str  # eligible | escalate | skip


class EligibilityEngine:
    def __init__(self, policy_path: Path | None = None) -> None:
        path = policy_path or Path("policies/eligibility.yaml")
        raw: dict[str, Any] = {}
        if path.exists():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self.eligible_types = set(raw.get("eligible_exception_types", []))
        self.ineligible_patterns = [re.compile(p) for p in raw.get("ineligible_patterns", [])]
        self.require_in_app = bool(raw.get("require_in_app_frames", True))

    def evaluate(self, issue: NormalizedIssue) -> EligibilityResult:
        if issue.status and issue.status.lower() in {"resolved", "ignored", "archived"}:
            return EligibilityResult(False, f"Issue status is {issue.status}", "skip")

        message_blob = " ".join(
            filter(
                None,
                [
                    issue.exception_type,
                    issue.exception_value,
                    issue.title,
                    " ".join(issue.exception_chain or []),
                ],
            )
        )
        for pattern in self.ineligible_patterns:
            if pattern.search(message_blob):
                return EligibilityResult(
                    False,
                    f"Matched ineligible operational pattern: {pattern.pattern}",
                    "escalate",
                )

        if self.require_in_app and not issue.in_app_frames:
            return EligibilityResult(False, "No in-application stack frames", "escalate")

        if self.eligible_types and issue.exception_type:
            # Allow subtypes / dotted names
            base = issue.exception_type.split(".")[-1]
            if base not in self.eligible_types and issue.exception_type not in self.eligible_types:
                # Still allow if clearly application logic and has frames — soft allow
                if not issue.in_app_frames:
                    return EligibilityResult(
                        False,
                        f"Exception type not in eligible set: {issue.exception_type}",
                        "escalate",
                    )

        if not issue.exception_type and not issue.in_app_frames:
            return EligibilityResult(False, "Missing exception data", "escalate")

        return EligibilityResult(True, "Passed deterministic eligibility rules", "eligible")
