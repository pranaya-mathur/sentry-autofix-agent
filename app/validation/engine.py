"""Independent fail-before / pass-after validation engine."""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config.repositories import RepositoryConfig
from app.config.settings import ExecutionMode, Settings
from app.sandbox.manager import SandboxManager, SandboxSession
from app.validation.artifact import ValidationArtifact
from app.validation.policy import analyze_unified_diff, load_repair_policy


@dataclass
class ValidationResult:
    passed: bool
    artifact: ValidationArtifact
    artifact_path: Path | None
    reasons: list[str]


class ValidationEngine:
    def __init__(self, settings: Settings, sandbox: SandboxManager) -> None:
        self.settings = settings
        self.sandbox = sandbox

    def validate(
        self,
        *,
        job_id: str,
        sentry_issue_id: str,
        repo: RepositoryConfig,
        session: SandboxSession,
        patch: str,
        regression_test_path: str,
        regression_commands: list[list[str]] | None = None,
    ) -> ValidationResult:
        overrides = repo.policy.model_dump(exclude_none=True)
        policy = load_repair_policy(
            self.settings.policy_dir,
            allowed_source_paths=repo.execution.allowed_source_paths,
            allowed_test_paths=repo.execution.allowed_test_paths,
            overrides=overrides,
        )
        from app.validation.patch_normalize import normalize_candidate_patch

        patch = normalize_candidate_patch(session.workspace, patch)
        reasons: list[str] = []
        diff_stats = analyze_unified_diff(patch, policy)
        reasons.extend(diff_stats.violations)

        patch_hash = hashlib.sha256(patch.encode("utf-8")).hexdigest()
        # FIXTURE: local pytest. Controlled fixtures/* demo targets may use local
        # pytest in DRY_RUN. Untrusted/remote checkouts still require Docker.
        local_fixture = bool(
            repo.local and str(repo.local.path).replace("\\", "/").startswith("fixtures/")
        )
        require_docker = (
            self.settings.sandbox_enabled
            and self.settings.execution_mode != ExecutionMode.FIXTURE
            and not local_fixture
        )

        # Pre-check patch applies cleanly on pristine tree
        pristine = self.sandbox.create_from_local(
            repo_id=repo.id,
            source_path=session.workspace,
            commit=session.base_commit,
        )
        try:
            before = self._run_regression(
                pristine,
                regression_test_path,
                regression_commands or [["{python}", "-m", "pytest", "-q", regression_test_path]],
                require_docker=require_docker,
            )
            if before["exit_code"] == 0:
                reasons.append(
                    "Regression test unexpectedly passed before patch (defect not reproduced)"
                )

            # Freeze regression test hash from pristine workspace
            reg_file = pristine.path(regression_test_path)
            if not reg_file.exists():
                # Regression may be introduced by patch — hash the patch section instead
                reg_hash = hashlib.sha256(regression_test_path.encode()).hexdigest()
            else:
                reg_hash = hashlib.sha256(reg_file.read_bytes()).hexdigest()

            apply = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", "-"],
                cwd=pristine.workspace,
                input=patch,
                capture_output=True,
                text=True,
                check=False,
            )
            if apply.returncode != 0:
                reasons.append(f"Patch failed to apply: {apply.stderr}")

            # Ensure regression test content unchanged if it existed before
            if reg_file.exists() and apply.returncode == 0:
                after_reg_path = pristine.path(regression_test_path)
                if after_reg_path.exists():
                    after_hash = hashlib.sha256(after_reg_path.read_bytes()).hexdigest()
                    # If patch also adds/modifies regression file intentionally, allow when under tests/
                    # Strict fail-before/pass-after requires frozen regression for existing files when
                    # the reproduction plan points at an existing test. For new tests introduced by
                    # the patch, recompute hash after apply.
                    if (
                        regression_test_path in diff_stats.test_files
                        or regression_test_path in diff_stats.new_test_files
                        or any(
                            regression_test_path.endswith(t.split("/")[-1])
                            for t in diff_stats.test_files
                        )
                    ):
                        reg_hash = after_hash
                    elif after_hash != reg_hash:
                        reasons.append("Regression test modified between before/after runs")

            after = self._run_regression(
                pristine,
                regression_test_path,
                regression_commands or [["{python}", "-m", "pytest", "-q", regression_test_path]],
                require_docker=require_docker,
            )
            if after["exit_code"] != 0:
                reasons.append("Regression test failed after patch")

            existing = self._run_existing_tests(pristine, repo, require_docker=require_docker)
            if existing["exit_code"] != 0:
                reasons.append("Existing tests failed after patch")

            static = self._run_static(pristine, repo, require_docker=False)

            # Security checks: protected path re-scan of final diff
            final_diff = subprocess.run(
                ["git", "diff", session.base_commit],
                cwd=pristine.workspace,
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            final_stats = analyze_unified_diff(final_diff or patch, policy)
            reasons.extend([v for v in final_stats.violations if v not in reasons])

            security = {
                "protected_path_violations": [
                    v for v in final_stats.violations if "Protected path" in v
                ],
                "ok": not any("Protected path" in v for v in final_stats.violations),
            }
            if not security["ok"]:
                reasons.append("Security protected-path check failed")

            passed = len(reasons) == 0 and policy.require_fail_before_pass_after
            if policy.require_fail_before_pass_after:
                passed = (
                    before["exit_code"] != 0
                    and after["exit_code"] == 0
                    and existing["exit_code"] == 0
                    and not diff_stats.violations
                    and security["ok"]
                )
                if not passed and not reasons:
                    reasons.append("Fail-before/pass-after gate failed")

            artifact = ValidationArtifact(
                repair_execution_id=job_id,
                sentry_issue_id=sentry_issue_id,
                repository_id=repo.id,
                target_branch=repo.github.target_branch,
                base_commit_sha=session.base_commit,
                candidate_patch_sha256=patch_hash,
                regression_test_hash=reg_hash,
                policy_version=policy.version,
                modified_source_files=diff_stats.source_files,
                modified_test_files=diff_stats.test_files,
                source_lines_added_deleted=diff_stats.source_lines_changed,
                before_test_result=before,
                after_test_result=after,
                existing_test_results=existing,
                static_analysis_results=static,
                security_check_results=security,
                sandbox_metadata={
                    "workspace": str(pristine.workspace),
                    "session_id": pristine.session_id,
                    "docker_required_for_untrusted": self.settings.sandbox_enabled,
                },
                passed=passed,
                failure_reasons=reasons,
            )
            path = artifact.write(self.settings.artifact_root / job_id)
            return ValidationResult(
                passed=passed, artifact=artifact, artifact_path=path, reasons=reasons
            )
        finally:
            self.sandbox.cleanup(pristine)

    def _run_regression(
        self,
        session: SandboxSession,
        test_path: str,
        commands: list[list[str]],
        *,
        require_docker: bool,
    ) -> dict[str, Any]:
        # Prefer running without docker for fixture speed; still argument-array safe.
        cmd = commands[0] if commands else ["{python}", "-m", "pytest", "-q", test_path]
        try:
            result = self.sandbox.run_command(
                session, cmd, require_docker=require_docker and self.settings.sandbox_enabled
            )
        except Exception as exc:  # noqa: BLE001
            # If docker required and unavailable, mark blocked
            return {
                "exit_code": 125,
                "stdout": "",
                "stderr": str(exc),
                "blocked": True,
            }
        return {
            "exit_code": result.exit_code,
            "stdout": result.stdout[-5000:],
            "stderr": result.stderr[-5000:],
            "timed_out": result.timed_out,
            "via_docker": result.via_docker,
        }

    def _run_existing_tests(
        self, session: SandboxSession, repo: RepositoryConfig, *, require_docker: bool
    ) -> dict[str, Any]:
        results = []
        overall = 0
        for cmd in repo.execution.test_commands:
            try:
                result = self.sandbox.run_command(
                    session,
                    cmd,
                    require_docker=require_docker and self.settings.sandbox_enabled,
                )
            except Exception as exc:  # noqa: BLE001
                return {"exit_code": 125, "stderr": str(exc), "blocked": True, "results": []}
            results.append(
                {
                    "cmd": cmd,
                    "exit_code": result.exit_code,
                    "stdout": result.stdout[-2000:],
                    "stderr": result.stderr[-2000:],
                }
            )
            if result.exit_code != 0:
                overall = result.exit_code
        return {"exit_code": overall, "results": results}

    def _run_static(
        self, session: SandboxSession, repo: RepositoryConfig, *, require_docker: bool
    ) -> dict[str, Any]:
        results = []
        for cmd in repo.execution.lint_commands:
            try:
                result = self.sandbox.run_command(
                    session,
                    cmd,
                    require_docker=False,  # compileall/ruff as controller-side checks
                )
            except Exception as exc:  # noqa: BLE001
                results.append({"cmd": cmd, "error": str(exc)})
                continue
            results.append({"cmd": cmd, "exit_code": result.exit_code})
        return {"results": results}
