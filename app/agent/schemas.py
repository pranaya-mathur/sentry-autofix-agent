"""Structured agent contracts."""

from __future__ import annotations

from pydantic import BaseModel, Field


class RootCauseReport(BaseModel):
    sentry_issue_id: str
    repository_id: str
    affected_release: str | None = None
    investigated_commit_sha: str
    pr_base_commit_sha: str
    exception_type: str | None = None
    exception_explanation: str
    root_cause: str
    affected_source_files: list[str] = Field(default_factory=list)
    affected_functions: list[str] = Field(default_factory=list)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    reproduction_strategy: str | None = None
    proposed_minimal_repair: str
    expected_side_effects: str | None = None
    remaining_uncertainty: str | None = None
    human_escalation_required: bool = False
