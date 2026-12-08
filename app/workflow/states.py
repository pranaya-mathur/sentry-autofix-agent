"""Central workflow state definitions and allowed transitions."""

from __future__ import annotations

from enum import StrEnum


class JobState(StrEnum):
    RECEIVED = "RECEIVED"
    CONTEXT_FETCHED = "CONTEXT_FETCHED"
    ELIGIBILITY_CHECKED = "ELIGIBILITY_CHECKED"
    REPOSITORY_RESOLVED = "REPOSITORY_RESOLVED"
    WORKSPACE_READY = "WORKSPACE_READY"
    INVESTIGATING = "INVESTIGATING"
    ROOT_CAUSE_IDENTIFIED = "ROOT_CAUSE_IDENTIFIED"
    REPRODUCING = "REPRODUCING"
    PATCH_GENERATED = "PATCH_GENERATED"
    VALIDATING = "VALIDATING"
    PR_READY = "PR_READY"
    PR_CREATED = "PR_CREATED"
    DRY_RUN_COMPLETE = "DRY_RUN_COMPLETE"
    AWAITING_HUMAN_REVIEW = "AWAITING_HUMAN_REVIEW"
    SKIPPED = "SKIPPED"
    DUPLICATE = "DUPLICATE"
    ALREADY_FIXED = "ALREADY_FIXED"
    INELIGIBLE = "INELIGIBLE"
    REPRODUCTION_FAILED = "REPRODUCTION_FAILED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL_STATES: set[JobState] = {
    JobState.SKIPPED,
    JobState.DUPLICATE,
    JobState.ALREADY_FIXED,
    JobState.INELIGIBLE,
    JobState.REPRODUCTION_FAILED,
    JobState.VALIDATION_FAILED,
    JobState.ESCALATED,
    JobState.FAILED,
    JobState.CANCELLED,
    JobState.DRY_RUN_COMPLETE,
    JobState.AWAITING_HUMAN_REVIEW,
}

ALLOWED_TRANSITIONS: dict[JobState, set[JobState]] = {
    JobState.RECEIVED: {
        JobState.CONTEXT_FETCHED,
        JobState.DUPLICATE,
        JobState.SKIPPED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.CONTEXT_FETCHED: {
        JobState.ELIGIBILITY_CHECKED,
        JobState.INELIGIBLE,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.ELIGIBILITY_CHECKED: {
        JobState.REPOSITORY_RESOLVED,
        JobState.INELIGIBLE,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.REPOSITORY_RESOLVED: {
        JobState.WORKSPACE_READY,
        JobState.ALREADY_FIXED,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.WORKSPACE_READY: {
        JobState.INVESTIGATING,
        JobState.ALREADY_FIXED,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.INVESTIGATING: {
        JobState.ROOT_CAUSE_IDENTIFIED,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.ROOT_CAUSE_IDENTIFIED: {
        JobState.REPRODUCING,
        JobState.PATCH_GENERATED,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.REPRODUCING: {
        JobState.PATCH_GENERATED,
        JobState.REPRODUCTION_FAILED,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.PATCH_GENERATED: {
        JobState.VALIDATING,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.VALIDATING: {
        JobState.PR_READY,
        JobState.VALIDATION_FAILED,
        JobState.PATCH_GENERATED,  # retry within repair budget
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.PR_READY: {
        JobState.PR_CREATED,
        JobState.DRY_RUN_COMPLETE,
        JobState.ESCALATED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.PR_CREATED: {
        JobState.AWAITING_HUMAN_REVIEW,
        JobState.FAILED,
    },
    JobState.DRY_RUN_COMPLETE: set(),
    JobState.AWAITING_HUMAN_REVIEW: set(),
}


class InvalidTransitionError(ValueError):
    pass


def is_terminal(state: JobState | str) -> bool:
    return JobState(state) in TERMINAL_STATES


def validate_transition(from_state: JobState | str, to_state: JobState | str) -> None:
    src = JobState(from_state)
    dst = JobState(to_state)
    if src == dst:
        return
    allowed = ALLOWED_TRANSITIONS.get(src, set())
    if dst not in allowed and dst not in {
        JobState.FAILED,
        JobState.CANCELLED,
        JobState.ESCALATED,
    }:
        # FAILED/CANCELLED/ESCALATED allowed from most active states for recovery
        if dst in {JobState.FAILED, JobState.CANCELLED, JobState.ESCALATED} and not is_terminal(
            src
        ):
            return
        raise InvalidTransitionError(f"Illegal transition {src} -> {dst}")
