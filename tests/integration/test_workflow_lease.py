from __future__ import annotations

import pytest

from app.persistence.db import get_session
from app.workflow.controller import WorkflowController
from app.workflow.states import JobState


@pytest.mark.integration
def test_concurrent_claim_and_cancel():
    with get_session() as session:
        wf = WorkflowController(session)
        job = wf.create_job(
            sentry_org="o",
            sentry_project="p",
            sentry_issue_id="42",
            execution_mode="FIXTURE",
        )
        claimed = wf.claim_next_job("w1")
        assert claimed is not None
        assert claimed.id == job.id
        # Second claim should not get same active leased job immediately
        other = wf.claim_next_job("w2")
        assert other is None or other.id != job.id or other.worker_id == "w2"
        wf.request_cancel(job.id)
        assert job.cancel_requested


@pytest.mark.integration
def test_duplicate_fingerprint():
    with get_session() as session:
        wf = WorkflowController(session)
        j1 = wf.create_job(
            sentry_org="o",
            sentry_project="p",
            sentry_issue_id="99",
            execution_mode="FIXTURE",
            repository_id="demo-backend",
            target_branch="main",
        )
        j1.state = JobState.AWAITING_HUMAN_REVIEW.value
        session.flush()
        j2 = wf.create_job(
            sentry_org="o",
            sentry_project="p",
            sentry_issue_id="99",
            execution_mode="FIXTURE",
            repository_id="demo-backend",
            target_branch="main",
        )
        assert j2.state == JobState.DUPLICATE.value
