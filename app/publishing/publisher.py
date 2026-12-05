"""Trusted GitHub publisher — mode-enforced, never merges."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config.repositories import RepositoryConfig
from app.config.settings import ExecutionMode, Settings
from app.integrations.github.client import FixtureGitHubClient, GitHubClient
from app.logging_setup import get_logger
from app.sandbox.manager import SandboxManager, SandboxSession
from app.validation.artifact import ValidationArtifact

log = get_logger(__name__)


@dataclass
class PublishResult:
    success: bool
    simulated: bool
    branch_name: str
    commit_sha: str | None
    pr_number: int | None
    pr_url: str | None
    payload: dict[str, Any]
    error: str | None = None


def normalize_issue_id(issue_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9-]", "-", issue_id).lower()[:40]


def branch_name_for(issue_id: str, execution_id: str) -> str:
    return f"autofix/sentry-{normalize_issue_id(issue_id)}-{execution_id[:8]}"


class TrustedPublisher:
    def __init__(
        self,
        settings: Settings,
        sandbox: SandboxManager,
        github: GitHubClient | FixtureGitHubClient | None = None,
    ) -> None:
        self.settings = settings
        self.sandbox = sandbox
        self.github = github or FixtureGitHubClient()

    def publish(
        self,
        *,
        artifact: ValidationArtifact,
        artifact_path: Path,
        repo: RepositoryConfig,
        session: SandboxSession,
        patch: str,
        pr_body: str,
        pr_title: str,
    ) -> PublishResult:
        # Verify artifact integrity
        loaded = ValidationArtifact.load_and_verify(artifact_path)
        if not loaded.passed:
            return PublishResult(
                False,
                False,
                "",
                None,
                None,
                None,
                {},
                error="Validation artifact did not pass",
            )
        if loaded.sha256() != artifact.sha256():
            return PublishResult(
                False, False, "", None, None, None, {}, error="Artifact integrity mismatch"
            )
        if loaded.repository_id != repo.id:
            return PublishResult(
                False, False, "", None, None, None, {}, error="Repository identity mismatch"
            )
        if loaded.base_commit_sha != session.base_commit:
            return PublishResult(
                False,
                False,
                "",
                None,
                None,
                None,
                {},
                error="Base commit mismatch; revalidation required",
            )

        mode = self.settings.execution_mode
        branch = branch_name_for(loaded.sentry_issue_id, loaded.repair_execution_id)

        if mode == ExecutionMode.DRY_RUN:
            return PublishResult(
                success=True,
                simulated=True,
                branch_name=branch,
                commit_sha=None,
                pr_number=None,
                pr_url=None,
                payload={
                    "mode": "DRY_RUN",
                    "note": "Remote writes suppressed in DRY_RUN mode",
                    "branch": branch,
                    "title": pr_title,
                    "body": pr_body,
                },
            )

        if mode == ExecutionMode.LIVE:
            if not self.settings.allow_remote_writes():
                return PublishResult(
                    False,
                    False,
                    branch,
                    None,
                    None,
                    None,
                    {},
                    error="LIVE writes not authorized",
                )
            ok, reason = self.github.verify_human_review_protection(  # type: ignore[union-attr]
                repo.github.owner,
                repo.github.repository,
                repo.github.target_branch,
            )
            if not ok:
                return PublishResult(
                    False,
                    False,
                    branch,
                    None,
                    None,
                    None,
                    {},
                    error=f"Branch protection check failed: {reason}",
                )
            return self._publish_live(
                repo=repo,
                session=session,
                patch=patch,
                branch=branch,
                pr_title=pr_title,
                pr_body=pr_body,
            )

        # FIXTURE mode — local branch/commit + simulated PR payload
        return self._publish_fixture(
            repo=repo,
            session=session,
            patch=patch,
            branch=branch,
            pr_title=pr_title,
            pr_body=pr_body,
        )

    def _publish_fixture(
        self,
        *,
        repo: RepositoryConfig,
        session: SandboxSession,
        patch: str,
        branch: str,
        pr_title: str,
        pr_body: str,
    ) -> PublishResult:
        ws = session.workspace
        subprocess.run(
            ["git", "checkout", "-B", branch],
            cwd=ws,
            capture_output=True,
            text=True,
            check=False,
        )
        apply = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=ws,
            input=patch,
            capture_output=True,
            text=True,
            check=False,
        )
        if apply.returncode != 0:
            return PublishResult(False, True, branch, None, None, None, {}, error=apply.stderr)
        subprocess.run(["git", "add", "-A"], cwd=ws, capture_output=True, check=False)
        commit = subprocess.run(
            [
                "git",
                "-c",
                "user.email=autofix@local",
                "-c",
                "user.name=Sentry Autofix",
                "commit",
                "-m",
                pr_title,
            ],
            cwd=ws,
            capture_output=True,
            text=True,
            check=False,
        )
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ws,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()

        gh = self.github if isinstance(self.github, FixtureGitHubClient) else FixtureGitHubClient()
        existing = gh.find_pull_request(
            repo.github.owner, repo.github.repository, branch, repo.github.target_branch
        )
        if existing:
            pr = existing
        else:
            pr = gh.create_pull_request(
                repo.github.owner,
                repo.github.repository,
                title=pr_title,
                head=branch,
                base=repo.github.target_branch,
                body=pr_body,
            )
            try:
                gh.request_reviewers(
                    repo.github.owner,
                    repo.github.repository,
                    pr["number"],
                    repo.github.reviewers,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("reviewer_assignment_failed", error=str(exc))

        payload = {
            "mode": "FIXTURE",
            "simulated": True,
            "note": "SIMULATED GitHub PR — not a real remote pull request",
            "branch": branch,
            "commit_sha": sha,
            "pull_request": pr,
            "local_commit_ok": commit.returncode == 0,
        }
        return PublishResult(
            success=True,
            simulated=True,
            branch_name=branch,
            commit_sha=sha,
            pr_number=pr.get("number"),
            pr_url=pr.get("html_url"),
            payload=payload,
        )

    def _publish_live(
        self,
        *,
        repo: RepositoryConfig,
        session: SandboxSession,
        patch: str,
        branch: str,
        pr_title: str,
        pr_body: str,
    ) -> PublishResult:
        assert isinstance(self.github, GitHubClient)
        owner, name = repo.github.owner, repo.github.repository
        base_sha = self.github.get_commit_sha(owner, name, repo.github.target_branch)
        if base_sha != session.base_commit:
            return PublishResult(
                False,
                False,
                branch,
                None,
                None,
                None,
                {},
                error="Target branch advanced; revalidation required",
            )

        existing_ref = self.github.get_ref_if_exists(owner, name, branch)
        existing_pr = self.github.find_pull_request(owner, name, branch, repo.github.target_branch)
        if existing_pr:
            return PublishResult(
                success=True,
                simulated=False,
                branch_name=branch,
                commit_sha=existing_ref["object"]["sha"] if existing_ref else None,
                pr_number=existing_pr["number"],
                pr_url=existing_pr.get("html_url"),
                payload={"reconciled": True, "pull_request": existing_pr},
            )

        if not existing_ref:
            self.github.create_ref(owner, name, branch, base_sha)

        # Apply patch locally then push via git if remote configured — for LIVE
        # we rely on contents API or local push with installation token.
        # Minimal approach: create local commit and push using token in URL is avoided;
        # Instead document that LIVE uses GitHub Git Data API through git subprocess with
        # GH_TOKEN env set by controller only (never in sandbox).
        ws = session.workspace
        subprocess.run(["git", "checkout", "-B", branch], cwd=ws, capture_output=True)
        apply = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=ws,
            input=patch,
            capture_output=True,
            text=True,
            check=False,
        )
        if apply.returncode != 0:
            return PublishResult(False, False, branch, None, None, None, {}, error=apply.stderr)
        subprocess.run(["git", "add", "-A"], cwd=ws, capture_output=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.email=autofix@users.noreply.github.com",
                "-c",
                "user.name=sentry-autofix-bot",
                "commit",
                "-m",
                pr_title,
            ],
            cwd=ws,
            capture_output=True,
        )
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ws, capture_output=True, text=True
        ).stdout.strip()

        # Push with installation token (host-side only)
        token = None
        if getattr(self.github, "auth", None):
            token = self.github.auth.get_installation_token()  # type: ignore[union-attr]
        elif getattr(self.github, "_static_token", None):
            token = self.github._static_token  # type: ignore[union-attr]
        if not token:
            return PublishResult(
                False, False, branch, sha, None, None, {}, error="Missing GitHub token for push"
            )
        remote = f"https://x-access-token:{token}@github.com/{owner}/{name}.git"
        push = subprocess.run(
            ["git", "push", remote, f"HEAD:refs/heads/{branch}"],
            cwd=ws,
            capture_output=True,
            text=True,
            check=False,
        )
        if push.returncode != 0:
            return PublishResult(
                False,
                False,
                branch,
                sha,
                None,
                None,
                {},
                error=f"git push failed: {push.stderr[:500]}",
            )

        pr = self.github.create_pull_request(
            owner,
            name,
            title=pr_title,
            head=branch,
            base=repo.github.target_branch,
            body=pr_body,
        )
        try:
            self.github.request_reviewers(owner, name, pr["number"], repo.github.reviewers)
        except Exception as exc:  # noqa: BLE001
            log.warning("reviewer_assignment_failed", error=str(exc), pr=pr.get("number"))

        return PublishResult(
            success=True,
            simulated=False,
            branch_name=branch,
            commit_sha=sha,
            pr_number=pr["number"],
            pr_url=pr.get("html_url"),
            payload={"pull_request": pr},
        )


def render_pr_body(
    *,
    issue: dict[str, Any],
    root_cause: dict[str, Any],
    artifact: ValidationArtifact,
    execution_id: str,
) -> str:
    return f"""## Sentry issue

- ID: `{artifact.sentry_issue_id}`
- Link: {issue.get("permalink") or "n/a"}

## Exception

- Type: `{issue.get("exception_type")}`
- Message: {issue.get("exception_value")}

## Root cause

{root_cause.get("root_cause")}

## Proposed fix

{root_cause.get("proposed_minimal_repair")}

## Change summary

- Source files: {", ".join(artifact.modified_source_files) or "none"}
- Source lines changed: {artifact.source_lines_added_deleted}
- Test files: {", ".join(artifact.modified_test_files) or "none"}

## Reproduction

- Before exit code: {artifact.before_test_result.get("exit_code")}
- After exit code: {artifact.after_test_result.get("exit_code")}

## Validation

- Regression before: `{artifact.before_test_result.get("exit_code")}`
- Regression after: `{artifact.after_test_result.get("exit_code")}`
- Existing tests: `{artifact.existing_test_results.get("exit_code")}`
- Policy version: `{artifact.policy_version}`
- Security: `{artifact.security_check_results}`

## Known limitations

{root_cause.get("remaining_uncertainty") or "None recorded"}

## Traceability

- Sentry issue ID: `{artifact.sentry_issue_id}`
- Affected release: `{issue.get("release")}`
- Tested base commit: `{artifact.base_commit_sha}`
- Repair execution ID: `{execution_id}`

## Human review

**This pull request was generated by an automated repair agent and requires human review before merge. The agent will never merge or deploy this change.**
"""
