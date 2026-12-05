"""SQLAlchemy persistence models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class RepairJob(Base):
    __tablename__ = "repair_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    sentry_org: Mapped[str] = mapped_column(String(255), nullable=False)
    sentry_project: Mapped[str] = mapped_column(String(255), nullable=False)
    sentry_issue_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    repository_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    target_branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    state: Mapped[str] = mapped_column(String(64), nullable=False, default="RECEIVED")
    execution_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="FIXTURE")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    model_request_count: Mapped[int] = mapped_column(Integer, default=0)
    tool_call_count: Mapped[int] = mapped_column(Integer, default=0)
    repair_attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    token_usage: Mapped[int] = mapped_column(Integer, default=0)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    base_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    investigated_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    release_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    escalation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    issue_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    root_cause: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    candidate_patch: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate_patch_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scenario_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    evidence: Mapped[list[EvidenceRecord]] = relationship(back_populates="job")
    transitions: Mapped[list[StateTransition]] = relationship(back_populates="job")
    validation_artifacts: Mapped[list[ValidationArtifactRecord]] = relationship(
        back_populates="job"
    )
    publications: Mapped[list[Publication]] = relationship(back_populates="job")


class IssueFingerprint(Base):
    __tablename__ = "issue_fingerprints"
    __table_args__ = (
        UniqueConstraint(
            "sentry_org",
            "sentry_project",
            "sentry_issue_id",
            "repository_id",
            "target_branch",
            name="uq_issue_fingerprint",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    sentry_org: Mapped[str] = mapped_column(String(255), nullable=False)
    sentry_project: Mapped[str] = mapped_column(String(255), nullable=False)
    sentry_issue_id: Mapped[str] = mapped_column(String(64), nullable=False)
    repository_id: Mapped[str] = mapped_column(String(128), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    repair_job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repair_jobs.id"), nullable=False
    )
    delivery_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvidenceRecord(Base):
    __tablename__ = "evidence_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("repair_jobs.id"), index=True)
    evidence_id: Mapped[str] = mapped_column(String(64), nullable=False)
    repository_id: Mapped[str | None] = mapped_column(String(128))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    file_path: Mapped[str | None] = mapped_column(String(1024))
    line_start: Mapped[int | None] = mapped_column(Integer)
    line_end: Mapped[int | None] = mapped_column(Integer)
    excerpt: Mapped[str | None] = mapped_column(Text)
    tool_origin: Mapped[str | None] = mapped_column(String(128))
    evidence_type: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped[RepairJob] = relationship(back_populates="evidence")


class ValidationArtifactRecord(Base):
    __tablename__ = "validation_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("repair_jobs.id"), index=True)
    artifact_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_path: Mapped[str | None] = mapped_column(String(1024))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped[RepairJob] = relationship(back_populates="validation_artifacts")


class Publication(Base):
    __tablename__ = "publications"
    __table_args__ = (
        UniqueConstraint("job_id", name="uq_publication_job"),
        UniqueConstraint("branch_name", "repository_full_name", name="uq_publication_branch"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("repair_jobs.id"), nullable=False)
    repository_full_name: Mapped[str] = mapped_column(String(512), nullable=False)
    branch_name: Mapped[str] = mapped_column(String(255), nullable=False)
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    pr_number: Mapped[int | None] = mapped_column(Integer)
    pr_url: Mapped[str | None] = mapped_column(String(1024))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped[RepairJob] = relationship(back_populates="publications")


class ApiUsage(Base):
    __tablename__ = "api_usage"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("repair_jobs.id"))
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StateTransition(Base):
    __tablename__ = "state_transitions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("repair_jobs.id"), index=True)
    from_state: Mapped[str | None] = mapped_column(String(64))
    to_state: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped[RepairJob] = relationship(back_populates="transitions")
