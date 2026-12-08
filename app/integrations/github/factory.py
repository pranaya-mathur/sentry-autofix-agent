"""Mode-aware GitHub client construction (never expose credentials to the agent)."""

from __future__ import annotations

from pathlib import Path

from app.config.settings import ExecutionMode, Settings
from app.integrations.github.auth import GitHubAppAuth
from app.integrations.github.client import FixtureGitHubClient, GitHubClient


class GitHubAuthError(RuntimeError):
    pass


def build_github_client(settings: Settings) -> GitHubClient | FixtureGitHubClient:
    mode = settings.execution_mode
    if mode == ExecutionMode.FIXTURE:
        return FixtureGitHubClient()

    # DRY_RUN / LIVE: real client when credentials exist
    token = (settings.github_token or "").strip()
    if token:
        return GitHubClient(token=token, api_base_url=settings.github_api_base_url)

    if (
        settings.github_app_id
        and settings.github_installation_id
        and settings.github_private_key_path
        and Path(settings.github_private_key_path).expanduser().exists()
    ):
        auth = GitHubAppAuth.from_key_file(
            app_id=settings.github_app_id,
            private_key_path=settings.github_private_key_path,
            installation_id=settings.github_installation_id,
            api_base_url=settings.github_api_base_url,
        )
        return GitHubClient(auth=auth, api_base_url=settings.github_api_base_url)

    # DRY_RUN/LIVE without credentials: return fixture only for DRY_RUN diagnostics.
    # LIVE callers must use require_live_github_client().
    if mode == ExecutionMode.LIVE:
        raise GitHubAuthError(
            "LIVE requires GITHUB_TOKEN or GitHub App credentials "
            "(GITHUB_APP_ID, GITHUB_INSTALLATION_ID, GITHUB_PRIVATE_KEY_PATH)"
        )
    return FixtureGitHubClient()


def require_live_github_client(settings: Settings) -> GitHubClient:
    client = build_github_client(settings)
    if isinstance(client, FixtureGitHubClient):
        raise GitHubAuthError("Refusing FixtureGitHubClient in LIVE mode")
    return client
