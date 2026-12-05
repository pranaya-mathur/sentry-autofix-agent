from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.config.settings import ExecutionMode, get_settings
from app.integrations.sentry.client import FixtureSentryClient
from app.integrations.sentry.normalize import normalize_issue_event
from app.persistence.db import get_session
from app.persistence.models import Publication
from app.workflow.controller import WorkflowController
from app.workflow.pipeline import RepairPipeline
from fixtures.sentry_payloads import SCENARIO_ISSUES


@pytest.mark.e2e
@pytest.mark.parametrize(
    "scenario,expected_states",
    [
        ("null_reference", {"AWAITING_HUMAN_REVIEW"}),
        ("missing_key", {"AWAITING_HUMAN_REVIEW"}),
        ("operational", {"ESCALATED", "INELIGIBLE"}),
        ("already_fixed", {"ALREADY_FIXED"}),
    ],
)
def test_fixture_scenarios(scenario: str, expected_states: set[str], tmp_path: Path):
    settings = get_settings()
    settings.execution_mode = ExecutionMode.FIXTURE
    settings.workspace_root = tmp_path / "ws"
    settings.artifact_root = tmp_path / "art"
    settings.ensure_directories()

    bundle = SCENARIO_ISSUES[scenario]
    client = FixtureSentryClient({bundle["issue"]["id"]: bundle})
    normalized = normalize_issue_event(
        issue=bundle["issue"],
        event=bundle["event"],
        organization="fixture-org",
        project="demo-backend",
    )
    with get_session() as session:
        wf = WorkflowController(session)
        job = wf.create_job(
            sentry_org="fixture-org",
            sentry_project="demo-backend",
            sentry_issue_id=str(bundle["issue"]["id"]),
            execution_mode="FIXTURE",
            issue_payload={"normalized": normalized.model_dump()},
            scenario_label=scenario,
            repository_id="demo-backend",
            target_branch="main",
        )
        pipeline = RepairPipeline(settings=settings, session=session, sentry=client)
        job = pipeline.process(job)
        assert job.state in expected_states
        if job.state == "AWAITING_HUMAN_REVIEW":
            pubs = session.scalars(select(Publication).where(Publication.job_id == job.id)).all()
            assert pubs
            assert pubs[0].simulated is True
