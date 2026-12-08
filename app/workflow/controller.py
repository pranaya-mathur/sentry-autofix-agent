"""Persistent workflow controller with state transitions and job leasing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.logging_setup import get_logger
from app.persistence.models import (
    IssueFingerprint,
    RepairJob,
    StateTransition,
)
from app.workflow.states import InvalidTransitionError, JobState, is_terminal, validate_transition

log = get_logger(__name__)


class WorkflowController:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_job(
        self,
        *,
        sentry_org: str,
        sentry_project: str,
        sentry_issue_id: str,
        execution_mode: str,
        issue_payload: dict[str, Any] | None = None,
        repository_id: str | None = None,
        target_branch: str | None = None,
        scenario_label: str | None = None,
        delivery_id: str | None = None,
    ) -> RepairJob:
        # Exact webhook delivery replay — return the prior job without new work.
        if delivery_id:
            prior_delivery = self.session.scalar(
                select(IssueFingerprint).where(IssueFingerprint.delivery_id == delivery_id)
            )
            if prior_delivery:
                prior_job = self.session.get(RepairJob, prior_delivery.repair_job_id)
                if prior_job:
                    return prior_job

        # Deduplicate when we know repo + branch
        if repository_id and target_branch:
            existing = self.session.scalar(
                select(IssueFingerprint).where(
                    IssueFingerprint.sentry_org == sentry_org,
                    IssueFingerprint.sentry_project == sentry_project,
                    IssueFingerprint.sentry_issue_id == sentry_issue_id,
                    IssueFingerprint.repository_id == repository_id,
                    IssueFingerprint.target_branch == target_branch,
                )
            )
            if existing:
                job = self.session.get(RepairJob, existing.repair_job_id)
                if job and not is_terminal(job.state):
                    return job
                # Terminal prior job — create DUPLICATE marker unless explicit rerun
                dup = RepairJob(
                    sentry_org=sentry_org,
                    sentry_project=sentry_project,
                    sentry_issue_id=sentry_issue_id,
                    repository_id=repository_id,
                    target_branch=target_branch,
                    execution_mode=execution_mode,
                    state=JobState.DUPLICATE.value,
                    issue_payload=issue_payload,
                    scenario_label=scenario_label,
                    failure_reason="Duplicate of prior repair job",
                )
                self.session.add(dup)
                self.session.flush()
                self._record_transition(dup, None, JobState.DUPLICATE, "duplicate fingerprint")
                return dup
        else:
            # Without repo mapping yet, still collapse concurrent deliveries for the same issue.
            active = self.session.scalar(
                select(RepairJob)
                .where(
                    RepairJob.sentry_org == sentry_org,
                    RepairJob.sentry_project == sentry_project,
                    RepairJob.sentry_issue_id == sentry_issue_id,
                    RepairJob.state.notin_([s.value for s in JobState if is_terminal(s)]),
                )
                .order_by(RepairJob.created_at.asc())
            )
            if active:
                return active

        job = RepairJob(
            sentry_org=sentry_org,
            sentry_project=sentry_project,
            sentry_issue_id=sentry_issue_id,
            repository_id=repository_id,
            target_branch=target_branch,
            execution_mode=execution_mode,
            state=JobState.RECEIVED.value,
            issue_payload=issue_payload,
            scenario_label=scenario_label,
        )
        self.session.add(job)
        self.session.flush()
        self._record_transition(job, None, JobState.RECEIVED, "job created")

        if repository_id and target_branch:
            fp = IssueFingerprint(
                sentry_org=sentry_org,
                sentry_project=sentry_project,
                sentry_issue_id=sentry_issue_id,
                repository_id=repository_id,
                target_branch=target_branch,
                repair_job_id=job.id,
                delivery_id=delivery_id,
            )
            self.session.add(fp)
        self.session.flush()
        return job

    def transition(
        self,
        job: RepairJob,
        to_state: JobState | str,
        *,
        reason: str | None = None,
        **fields: Any,
    ) -> RepairJob:
        dst = JobState(to_state)
        validate_transition(job.state, dst)
        prev = job.state
        job.state = dst.value
        for key, value in fields.items():
            if hasattr(job, key):
                setattr(job, key, value)
        job.updated_at = datetime.now(UTC)
        self._record_transition(job, JobState(prev) if prev else None, dst, reason)
        self.session.flush()
        log.info(
            "state_transition",
            repair_id=job.id,
            from_state=prev,
            to_state=dst.value,
            reason=reason,
        )
        return job

    def _record_transition(
        self,
        job: RepairJob,
        from_state: JobState | None,
        to_state: JobState,
        reason: str | None,
    ) -> None:
        self.session.add(
            StateTransition(
                job_id=job.id,
                from_state=from_state.value if from_state else None,
                to_state=to_state.value,
                reason=reason,
            )
        )

    def claim_next_job(self, worker_id: str, lease_seconds: int = 120) -> RepairJob | None:
        now = datetime.now(UTC)
        active = {
            s.value
            for s in JobState
            if s
            not in {
                JobState.SKIPPED,
                JobState.DUPLICATE,
                JobState.ALREADY_FIXED,
                JobState.INELIGIBLE,
                JobState.REPRODUCTION_FAILED,
                JobState.VALIDATION_FAILED,
                JobState.ESCALATED,
                JobState.FAILED,
                JobState.CANCELLED,
                JobState.AWAITING_HUMAN_REVIEW,
                JobState.PR_CREATED,
                JobState.DRY_RUN_COMPLETE,
            }
        }
        # Prefer jobs without lease or expired lease
        stmt = (
            select(RepairJob)
            .where(
                RepairJob.state.in_(active),
                RepairJob.cancel_requested.is_(False),
                or_(
                    RepairJob.worker_id.is_(None),
                    RepairJob.lease_expires_at.is_(None),
                    RepairJob.lease_expires_at < now,
                ),
                RepairJob.attempt_count < RepairJob.max_attempts,
            )
            .order_by(RepairJob.created_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        try:
            job = self.session.scalar(stmt)
        except Exception:
            # SQLite may not support SKIP LOCKED — fall back
            stmt = (
                select(RepairJob)
                .where(
                    RepairJob.state.in_(active),
                    RepairJob.cancel_requested.is_(False),
                    or_(
                        RepairJob.worker_id.is_(None),
                        RepairJob.lease_expires_at.is_(None),
                        RepairJob.lease_expires_at < now,
                    ),
                    RepairJob.attempt_count < RepairJob.max_attempts,
                )
                .order_by(RepairJob.created_at.asc())
                .limit(1)
            )
            job = self.session.scalar(stmt)

        if not job:
            return None

        job.worker_id = worker_id
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.last_heartbeat_at = now
        job.attempt_count = (job.attempt_count or 0) + 1
        self.session.flush()
        return job

    def heartbeat(self, job: RepairJob, lease_seconds: int = 120) -> None:
        now = datetime.now(UTC)
        job.last_heartbeat_at = now
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        self.session.flush()

    def request_cancel(self, job_id: str) -> RepairJob | None:
        job = self.session.get(RepairJob, job_id)
        if not job:
            return None
        if is_terminal(job.state):
            return job
        job.cancel_requested = True
        self.session.flush()
        return job

    def apply_cancel_if_requested(self, job: RepairJob) -> bool:
        if job.cancel_requested and not is_terminal(job.state):
            try:
                self.transition(job, JobState.CANCELLED, reason="cancel requested")
            except InvalidTransitionError:
                job.state = JobState.CANCELLED.value
                self._record_transition(
                    job, JobState(job.state), JobState.CANCELLED, "forced cancel"
                )
            return True
        return False

    def register_fingerprint(
        self,
        job: RepairJob,
        *,
        repository_id: str,
        target_branch: str,
        delivery_id: str | None = None,
    ) -> None:
        existing = self.session.scalar(
            select(IssueFingerprint).where(
                IssueFingerprint.sentry_org == job.sentry_org,
                IssueFingerprint.sentry_project == job.sentry_project,
                IssueFingerprint.sentry_issue_id == job.sentry_issue_id,
                IssueFingerprint.repository_id == repository_id,
                IssueFingerprint.target_branch == target_branch,
            )
        )
        if existing:
            return
        self.session.add(
            IssueFingerprint(
                sentry_org=job.sentry_org,
                sentry_project=job.sentry_project,
                sentry_issue_id=job.sentry_issue_id,
                repository_id=repository_id,
                target_branch=target_branch,
                repair_job_id=job.id,
                delivery_id=delivery_id,
            )
        )
        job.repository_id = repository_id
        job.target_branch = target_branch
        self.session.flush()

    def release_expired_leases(self) -> int:
        now = datetime.now(UTC)
        result = self.session.execute(
            update(RepairJob)
            .where(
                and_(
                    RepairJob.lease_expires_at.is_not(None),
                    RepairJob.lease_expires_at < now,
                    RepairJob.worker_id.is_not(None),
                )
            )
            .values(worker_id=None)
        )
        self.session.flush()
        return result.rowcount or 0
