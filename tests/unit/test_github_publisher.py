from __future__ import annotations

from pathlib import Path

from app.config.repositories import load_repository_config
from app.config.settings import ExecutionMode, get_settings
from app.integrations.github.client import FixtureGitHubClient
from app.publishing.publisher import TrustedPublisher, branch_name_for
from app.sandbox.manager import SandboxManager
from app.validation.artifact import ValidationArtifact


def test_branch_naming():
    assert branch_name_for("ABC/123", "abcdef12-xxxx").startswith("autofix/sentry-abc-123-")


def test_dry_run_no_remote_writes(tmp_path: Path):
    settings = get_settings()
    settings.execution_mode = ExecutionMode.DRY_RUN
    settings.artifact_root = tmp_path / "art"
    settings.workspace_root = tmp_path / "ws"
    settings.ensure_directories()
    sm = SandboxManager(settings)
    session = sm.create_from_local(
        repo_id="demo-backend", source_path=Path("fixtures/demo-backend")
    )
    repo = load_repository_config("config/repositories.yaml")[0]
    artifact = ValidationArtifact(
        repair_execution_id="rid",
        sentry_issue_id="1",
        repository_id=repo.id,
        target_branch="main",
        base_commit_sha=session.base_commit,
        candidate_patch_sha256="abc",
        passed=True,
    )
    path = artifact.write(settings.artifact_root)
    pub = TrustedPublisher(settings, sm, FixtureGitHubClient())
    result = pub.publish(
        artifact=artifact,
        artifact_path=path,
        repo=repo,
        session=session,
        patch="",
        pr_body="body",
        pr_title="title",
    )
    assert result.success
    assert result.simulated
    assert result.pr_number is None
    sm.cleanup(session)


def test_duplicate_publication_reconcile(tmp_path: Path):
    settings = get_settings()
    settings.execution_mode = ExecutionMode.FIXTURE
    settings.artifact_root = tmp_path / "art"
    settings.workspace_root = tmp_path / "ws"
    settings.ensure_directories()
    sm = SandboxManager(settings)
    session = sm.create_from_local(
        repo_id="demo-backend", source_path=Path("fixtures/demo-backend")
    )
    repo = load_repository_config("config/repositories.yaml")[0]
    gh = FixtureGitHubClient()
    artifact = ValidationArtifact(
        repair_execution_id="rid2",
        sentry_issue_id="1001",
        repository_id=repo.id,
        target_branch="main",
        base_commit_sha=session.base_commit,
        candidate_patch_sha256="abc",
        passed=True,
    )
    path = artifact.write(settings.artifact_root)
    pub = TrustedPublisher(settings, sm, gh)
    from fixtures.scripts import patch_for_scenario

    patch = patch_for_scenario("boundary", session.workspace)
    r1 = pub.publish(
        artifact=artifact,
        artifact_path=path,
        repo=repo,
        session=session,
        patch=patch,
        pr_body="b",
        pr_title="t",
    )
    # Second publish with a fresh workspace reconciles to the same simulated PR
    session2 = sm.create_from_local(
        repo_id="demo-backend", source_path=Path("fixtures/demo-backend")
    )
    artifact2 = ValidationArtifact(
        repair_execution_id="rid2",
        sentry_issue_id="1001",
        repository_id=repo.id,
        target_branch="main",
        base_commit_sha=session2.base_commit,
        candidate_patch_sha256="abc",
        passed=True,
    )
    path2 = artifact2.write(settings.artifact_root)
    patch2 = patch_for_scenario("boundary", session2.workspace)
    r2 = pub.publish(
        artifact=artifact2,
        artifact_path=path2,
        repo=repo,
        session=session2,
        patch=patch2,
        pr_body="b",
        pr_title="t",
    )
    assert r1.success and r2.success
    assert r1.pr_number == r2.pr_number
    sm.cleanup(session)
    sm.cleanup(session2)
