import pytest

from app.workflow.states import InvalidTransitionError, JobState, validate_transition


def test_allowed_transition():
    validate_transition(JobState.RECEIVED, JobState.CONTEXT_FETCHED)


def test_illegal_transition():
    with pytest.raises(InvalidTransitionError):
        validate_transition(JobState.RECEIVED, JobState.PR_CREATED)
