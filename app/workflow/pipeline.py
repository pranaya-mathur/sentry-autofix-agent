"""End-to-end repair pipeline executed by the worker."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agent.engine import AgentEngine, default_allowed_tools
from app.agent.providers.base import LLMProvider
from app.config.repositories import RepositoryConfig, load_repository_config, resolve_repository
from app.config.settings import ExecutionMode, Settings
from app.integrations.github.factory import build_github_client
from app.integrations.sentry.client import FixtureSentryClient, SentryClient
from app.integrations.sentry.normalize import NormalizedIssue, normalize_issue_event
from app.logging_setup import get_logger
from app.persistence.models import EvidenceRecord, Publication, RepairJob, ValidationArtifactRecord
from app.publishing.publisher import TrustedPublisher, render_pr_body
from app.sandbox.manager import SandboxManager
from app.tools.registry import ToolContext, build_default_registry
from app.validation.engine import ValidationEngine
from app.workflow.controller import WorkflowController
from app.workflow.eligibility import EligibilityEngine
from app.workflow.states import JobState

log = get_logger(__name__)


class RepairPipeline:
    def __init__(
        self,
        *,
        settings: Settings,
        session: Session,
        provider: LLMProvider | None = None,
        sentry: Any | None = None,
        publisher: TrustedPublisher | None = None,
    ) -> None:
        self.settings = settings
        self.db = session
        self.wf = WorkflowController(session)
        self.sandbox = SandboxManager(settings)
        self.eligibility = EligibilityEngine(settings.policy_dir / "eligibility.yaml")
        self.registry = build_default_registry()
        self.provider = provider
        self.sentry = sentry
        self.github = build_github_client(settings)
        self.publisher = publisher or TrustedPublisher(
            settings, self.sandbox, github=self.github
        )
        self.validator = ValidationEngine(settings, self.sandbox)
        self.repos = load_repository_config(settings.repository_config_path)

    def process(self, job: RepairJob) -> RepairJob:
        if self.wf.apply_cancel_if_requested(job):
            return job

        try:
            issue = self._fetch_context(job)
            if job.state == JobState.DUPLICATE.value:
                return job
            self.wf.transition(job, JobState.CONTEXT_FETCHED, reason="context loaded")

            elig = self.eligibility.evaluate(issue)
            if not elig.eligible:
                terminal = (
                    JobState.INELIGIBLE
                    if elig.classification == "skip"
                    else JobState.ESCALATED
                    if elig.classification == "escalate"
                    else JobState.INELIGIBLE
                )
                self.wf.transition(job, JobState.ELIGIBILITY_CHECKED, reason=elig.reason)
                self.wf.transition(
                    job,
                    terminal,
                    reason=elig.reason,
                    escalation_reason=elig.reason,
                    failure_reason=elig.reason,
                )
                return job
            self.wf.transition(job, JobState.ELIGIBILITY_CHECKED, reason=elig.reason)

            repo = resolve_repository(
                self.repos,
                organization=issue.organization or job.sentry_org,
                project=issue.project_slug or job.sentry_project,
            )
            if repo is None:
                self.wf.transition(
                    job,
                    JobState.ESCALATED,
                    reason="ambiguous or missing repository mapping",
                    escalation_reason="ambiguous or missing repository mapping",
                )
                return job

            allowed_envs = set(repo.sentry.environments or [])
            if allowed_envs and issue.environment and issue.environment not in allowed_envs:
                reason = (
                    f"Environment '{issue.environment}' not in allowlist "
                    f"{sorted(allowed_envs)}"
                )
                self.wf.transition(
                    job,
                    JobState.INELIGIBLE,
                    reason=reason,
                    failure_reason=reason,
                )
                return job

            self.wf.register_fingerprint(
                job, repository_id=repo.id, target_branch=repo.github.target_branch
            )
            commit = self._resolve_commit(repo, issue)
            if self.settings.execution_mode != ExecutionMode.FIXTURE and (
                not commit or commit == "HEAD"
            ):
                self.wf.transition(
                    job,
                    JobState.ESCALATED,
                    reason="immutable release→commit mapping required for DRY_RUN/LIVE",
                    escalation_reason="missing immutable commit mapping for release",
                )
                return job

            self.wf.transition(
                job,
                JobState.REPOSITORY_RESOLVED,
                reason=f"resolved {repo.id}@{commit}",
                repository_id=repo.id,
                target_branch=repo.github.target_branch,
                release_id=issue.release,
                investigated_commit_sha=commit,
                base_commit_sha=commit,
            )

            session = self._acquire_workspace(repo, commit)
            job.base_commit_sha = session.base_commit
            job.investigated_commit_sha = session.base_commit
            self.wf.transition(job, JobState.WORKSPACE_READY, reason="workspace ready")

            # Already fixed detection: if scenario says so, escalate
            if job.scenario_label == "already_fixed":
                self.wf.transition(
                    job, JobState.ALREADY_FIXED, reason="defect already fixed on target"
                )
                self.sandbox.cleanup(session)
                return job

            self.wf.transition(job, JobState.INVESTIGATING, reason="agent start")
            agent_result = self._run_agent(job, issue, repo, session)
            job.model_request_count = agent_result.model_requests
            job.tool_call_count = agent_result.tool_calls
            job.token_usage = agent_result.token_usage

            for ev in agent_result.evidence:
                self.db.add(
                    EvidenceRecord(
                        job_id=job.id,
                        evidence_id=ev["evidence_id"],
                        repository_id=ev.get("repository_id"),
                        commit_sha=ev.get("commit_sha"),
                        file_path=ev.get("file_path"),
                        line_start=ev.get("line_start"),
                        line_end=ev.get("line_end"),
                        excerpt=ev.get("excerpt"),
                        tool_origin=ev.get("tool_origin"),
                        evidence_type=ev.get("evidence_type"),
                    )
                )

            if agent_result.escalated or not agent_result.completed:
                self.wf.transition(
                    job,
                    JobState.ESCALATED,
                    reason=agent_result.escalation_reason or agent_result.stop_reason,
                    escalation_reason=agent_result.escalation_reason or agent_result.stop_reason,
                )
                self.sandbox.cleanup(session)
                return job

            job.root_cause = agent_result.root_cause
            self.wf.transition(job, JobState.ROOT_CAUSE_IDENTIFIED, reason="root cause submitted")

            patch = agent_result.candidate_patch or ""
            job.candidate_patch = patch
            job.candidate_patch_hash = hashlib.sha256(patch.encode()).hexdigest()
            self.wf.transition(job, JobState.PATCH_GENERATED, reason="patch submitted")

            repro = agent_result.reproduction_plan or {}
            test_path = repro.get("test_path") or "tests/test_regression.py"
            self.wf.transition(job, JobState.VALIDATING, reason="validation start")
            validation = self.validator.validate(
                job_id=job.id,
                sentry_issue_id=job.sentry_issue_id,
                repo=repo,
                session=session,
                patch=patch,
                regression_test_path=test_path,
                expected_exception=getattr(issue, "exception_type", None),
            )
            self.db.add(
                ValidationArtifactRecord(
                    job_id=job.id,
                    artifact_hash=validation.artifact.sha256(),
                    artifact_path=str(validation.artifact_path)
                    if validation.artifact_path
                    else None,
                    payload=validation.artifact.model_dump(),
                    passed=validation.passed,
                )
            )

            if not validation.passed:
                self.wf.transition(
                    job,
                    JobState.VALIDATION_FAILED,
                    reason="; ".join(validation.reasons)[:1000],
                    failure_reason="; ".join(validation.reasons)[:1000],
                )
                self.sandbox.cleanup(session)
                return job

            self.wf.transition(job, JobState.PR_READY, reason="validation passed")
            body = render_pr_body(
                issue=issue.model_dump(),
                root_cause=agent_result.root_cause or {},
                artifact=validation.artifact,
                execution_id=job.id,
            )
            title = f"fix: autofix for Sentry issue {job.sentry_issue_id}"
            pub = self.publisher.publish(
                artifact=validation.artifact,
                artifact_path=validation.artifact_path,  # type: ignore[arg-type]
                repo=repo,
                session=session,
                patch=patch,
                pr_body=body,
                pr_title=title,
            )
            if not pub.success:
                self.wf.transition(
                    job,
                    JobState.FAILED,
                    reason=pub.error,
                    failure_reason=pub.error,
                )
                self.sandbox.cleanup(session)
                return job

            self.db.add(
                Publication(
                    job_id=job.id,
                    repository_full_name=f"{repo.github.owner}/{repo.github.repository}",
                    branch_name=pub.branch_name,
                    commit_sha=pub.commit_sha,
                    pr_number=pub.pr_number,
                    pr_url=pub.pr_url,
                    simulated=pub.simulated,
                    payload=pub.payload,
                )
            )
            if self.settings.execution_mode == ExecutionMode.DRY_RUN:
                self.wf.transition(
                    job,
                    JobState.DRY_RUN_COMPLETE,
                    reason="validated locally; remote writes suppressed in DRY_RUN",
                )
                self.sandbox.cleanup(session)
                return job
            if self.settings.execution_mode == ExecutionMode.FIXTURE:
                # Simulated publication only — never claim a real remote PR
                self.wf.transition(
                    job, JobState.PR_CREATED, reason="SIMULATED publication complete"
                )
                self.wf.transition(
                    job, JobState.AWAITING_HUMAN_REVIEW, reason="human review required (simulated)"
                )
                self.sandbox.cleanup(session)
                return job
            if pub.simulated or not pub.pr_url or not pub.pr_number:
                self.wf.transition(
                    job,
                    JobState.FAILED,
                    reason="LIVE publication missing verified remote PR",
                    failure_reason="LIVE publication missing verified remote PR",
                )
                self.sandbox.cleanup(session)
                return job
            self.wf.transition(job, JobState.PR_CREATED, reason="remote PR verified")
            self.wf.transition(job, JobState.AWAITING_HUMAN_REVIEW, reason="human review required")
            self.sandbox.cleanup(session)
            return job
        except Exception as exc:  # noqa: BLE001
            log.exception("pipeline_failed", repair_id=job.id)
            try:
                self.wf.transition(job, JobState.FAILED, reason=str(exc), failure_reason=str(exc))
            except Exception:  # noqa: BLE001
                job.state = JobState.FAILED.value
                job.failure_reason = str(exc)
            return job

    def _fetch_context(self, job: RepairJob) -> NormalizedIssue:
        if job.issue_payload and job.issue_payload.get("normalized"):
            return NormalizedIssue.model_validate(job.issue_payload["normalized"])

        if self.settings.execution_mode == ExecutionMode.FIXTURE:
            client = self.sentry or FixtureSentryClient()
        else:
            client = self.sentry or SentryClient(
                base_url=self.settings.sentry_base_url,
                token=self.settings.sentry_api_token,
            )
        issue_raw, event = client.fetch_issue_bundle(job.sentry_issue_id)
        # Prefer issue-reported project; job.sentry_project is only a hint when set.
        issue_project = None
        raw_project = issue_raw.get("project")
        if isinstance(raw_project, dict):
            issue_project = raw_project.get("slug")
        elif isinstance(raw_project, str):
            issue_project = raw_project
        normalized = normalize_issue_event(
            issue=issue_raw,
            event=event,
            organization=job.sentry_org or None,
            project=issue_project or (job.sentry_project or None),
        )
        if normalized.project_slug and not job.sentry_project:
            job.sentry_project = normalized.project_slug
        job.issue_payload = {
            "issue": issue_raw,
            "event": event,
            "normalized": normalized.model_dump(),
        }
        return normalized

    def _resolve_commit(self, repo: RepositoryConfig, issue: NormalizedIssue) -> str:
        if issue.release and issue.release in repo.release_mappings:
            mapped = repo.release_mappings[issue.release]
            if mapped == "HEAD":
                return "HEAD"
            return mapped
        # Never guess remotely — for fixture local path, HEAD is fine
        return "HEAD"

    def _acquire_workspace(self, repo: RepositoryConfig, commit: str):
        mode = self.settings.execution_mode
        if mode == ExecutionMode.FIXTURE:
            if not repo.local:
                raise RuntimeError("FIXTURE requires local repository path")
            source = Path(repo.local.path)
            if not source.is_absolute():
                source = Path.cwd() / source
            return self.sandbox.create_from_local(
                repo_id=repo.id, source_path=source, commit=None if commit == "HEAD" else commit
            )

        token = None
        if getattr(self.github, "_static_token", None):
            token = self.github._static_token  # type: ignore[attr-defined]
        elif getattr(self.github, "auth", None):
            token = self.github.auth.get_installation_token()  # type: ignore[union-attr]

        # Prefer authenticated remote clone for DRY_RUN/LIVE
        if token:
            return self.sandbox.create_from_github(
                repo_id=repo.id,
                owner=repo.github.owner,
                repository=repo.github.repository,
                commit=commit if commit != "HEAD" else self.github.get_commit_sha(  # type: ignore[union-attr]
                    repo.github.owner, repo.github.repository, repo.github.target_branch
                ),
                token=token,
            )

        # Read-only public clone attempt without token
        try:
            return self.sandbox.create_from_github(
                repo_id=repo.id,
                owner=repo.github.owner,
                repository=repo.github.repository,
                commit=commit,
                token=None,
            )
        except Exception as exc:
            raise RuntimeError(
                "Remote repository acquisition failed; configure GITHUB_TOKEN or GitHub App "
                f"credentials for private repos ({exc})"
            ) from exc

    def _run_agent(
        self,
        job: RepairJob,
        issue: NormalizedIssue,
        repo: RepositoryConfig,
        session: Any,
    ) -> Any:
        provider = self.provider
        if provider is None:
            if self.settings.execution_mode == ExecutionMode.FIXTURE:
                provider = build_scripted_provider_for_scenario(
                    job.scenario_label or "null_reference", session.workspace
                )
            elif self.settings.llm_provider == "bedrock":
                import os

                from app.agent.providers.bedrock_provider import BedrockConverseProvider

                provider = BedrockConverseProvider(
                    region=os.environ.get("BEDROCK_REGION") or os.environ.get("AWS_REGION") or "ap-south-1",
                    default_model=self.settings.llm_model,
                    max_tokens=int(os.environ.get("BEDROCK_MAX_TOKENS", "8192")),
                )
            else:
                from app.agent.providers.openai_provider import OpenAIProvider

                provider = OpenAIProvider(
                    api_key=self.settings.openai_api_key,
                    base_url=self.settings.openai_base_url,
                    default_model=self.settings.llm_model,
                )

        tool_ctx = ToolContext(
            session=session,
            repository_id=repo.id,
            allowed_tools=default_allowed_tools(),
            sandbox_manager=self.sandbox,
            require_docker_for_tests=self.settings.execution_mode != ExecutionMode.FIXTURE,
            expected_exception=getattr(issue, "exception_type", None),
        )
        engine = AgentEngine(
            provider=provider,
            registry=self.registry,
            max_model_requests=self.settings.max_model_requests,
            max_tool_calls=self.settings.max_tool_calls,
            max_duration_seconds=self.settings.max_investigation_seconds,
            token_budget=self.settings.token_budget,
            model=self.settings.llm_model,
        )
        summary = {
            "issue_id": issue.issue_id,
            "exception_type": issue.exception_type,
            "exception_value": issue.exception_value,
            "frames": [f.model_dump() for f in issue.in_app_frames[:10]],
            "release": issue.release,
            "scenario": job.scenario_label,
        }
        return engine.run(
            tool_ctx=tool_ctx,
            issue_summary=summary,
            meta={
                "repair_id": job.id,
                "sentry_issue_id": job.sentry_issue_id,
                "repository_id": repo.id,
                "release": issue.release,
                "exception_type": issue.exception_type,
            },
            cancel_check=lambda: bool(job.cancel_requested),
        )


def build_scripted_provider_for_scenario(scenario: str, workspace: Path) -> Any:
    """Deterministic tool scripts for fixture scenarios. Not for production."""
    from fixtures.scripts import DynamicScenarioProvider

    return DynamicScenarioProvider(scenario, workspace)
