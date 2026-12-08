import pytest

from app.config.settings import ExecutionMode, Settings
from app.integrations.github.client import FixtureGitHubClient, GitHubClient
from app.integrations.github.factory import GitHubAuthError, build_github_client


def test_fixture_mode_uses_fixture_client():
    s = Settings(execution_mode=ExecutionMode.FIXTURE)
    assert isinstance(build_github_client(s), FixtureGitHubClient)


def test_live_without_creds_raises():
    s = Settings(
        execution_mode=ExecutionMode.LIVE,
        live_execution_authorized=True,
        github_token="",
        github_app_id="",
        github_installation_id="",
        github_private_key_path="",
    )
    with pytest.raises(GitHubAuthError):
        build_github_client(s)


def test_token_builds_real_client():
    s = Settings(execution_mode=ExecutionMode.DRY_RUN, github_token="ghp_test_token_not_real")
    client = build_github_client(s)
    assert isinstance(client, GitHubClient)
