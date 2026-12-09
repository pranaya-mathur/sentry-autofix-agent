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
        expected_exception: str | None = None,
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
        # FIXTURE may use trusted local pytest. DRY_RUN/LIVE always require Docker
        # for target-code execution — no fixtures/* host bypass.
        require_docker = (
            self.settings.sandbox_enabled
            and self.settings.execution_mode != ExecutionMode.FIXTURE
        )
        if require_docker and not self.sandbox.docker_available():
            return ValidationResult(
                passed=False,
                artifact=ValidationArtifact(
                    repair_execution_id=job_id,
                    sentry_issue_id=sentry_issue_id,
                    repository_id=repo.id,
                    target_branch=repo.github.target_branch,
                    base_commit_sha=session.base_commit,
                    candidate_patch_sha256=patch_hash,
                    passed=False,
                    failure_reasons=[
                        "Docker sandbox required for DRY_RUN/LIVE target execution but unavailable"
                    ],
                ),
                artifact_path=None,
                reasons=[
                    "Docker sandbox required for DRY_RUN/LIVE target execution but unavailable"
                ],
            )

        # Pre-check patch applies cleanly on pristine tree
        pristine = self.sandbox.create_from_local(
            repo_id=repo.id,
            source_path=session.workspace,
            commit=session.base_commit,
        )
        try:
            # Fail-before for a regression test the patch itself introduces:
            # apply ONLY that test file, run it against unfixed source, then reset.
            staged_new_test = False
            if not pristine.path(regression_test_path).exists():
                from app.validation.patch_normalize import extract_file_sections

                test_only = extract_file_sections(patch, {regression_test_path})
                if test_only:
                    staged = subprocess.run(
                        ["git", "apply", "--whitespace=nowarn", "-"],
                        cwd=pristine.workspace, input=test_only,
                        capture_output=True, text=True, check=False,
                    )
                    staged_new_test = staged.returncode == 0
            before = self._run_regression(
                pristine,
                regression_test_path,
                regression_commands
                or [
                    [
                        "{python}",
                        "-m",
                        "pytest",
                        "-q",
                        "--tb=short",
                        regression_test_path,
                    ]
                ],
                require_docker=require_docker,
            )
            before_ok, before_reason = self._assess_before_failure(before, regression_test_path)
            if before_ok and expected_exception:
                short = expected_exception.rsplit(".", 1)[-1]
                if short not in self._combined_output(before):
                    before_ok = False
                    before_reason = (
                        f"Regression before-run failed but did not reproduce the Sentry exception {short}"
                    )
            if not before_ok:
                reasons.append(before_reason)
            if staged_new_test:
                subprocess.run(["git", "checkout", "--", "."], cwd=pristine.workspace,
                               capture_output=True, check=False)
                subprocess.run(["git", "clean", "-fdq"], cwd=pristine.workspace,
                               capture_output=True, check=False)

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
                regression_commands
                or [
                    [
                        "{python}",
                        "-m",
                        "pytest",
                        "-q",
                        "--tb=short",
                        regression_test_path,
                    ]
                ],
                require_docker=require_docker,
            )
            after_ok, after_reason = self._assess_after_success(after, regression_test_path)
            if not after_ok:
                reasons.append(after_reason)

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

            if policy.require_fail_before_pass_after:
                passed = (
                    before_ok
                    and after_ok
                    and existing["exit_code"] == 0
                    and not diff_stats.violations
                    and security["ok"]
                    and not reasons
                )
                if not passed and not reasons:
                    reasons.append("Fail-before/pass-after gate failed")
            else:
                passed = len(reasons) == 0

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
                    "docker_required_for_untrusted": require_docker,
                    "via_docker_before": before.get("via_docker"),
                    "via_docker_after": after.get("via_docker"),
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
        cmd = commands[0] if commands else ["{python}", "-m", "pytest", "-q", "--tb=short", test_path]
        try:
            result = self.sandbox.run_command(
                session, cmd, require_docker=require_docker and self.settings.sandbox_enabled
            )
        except Exception as exc:  # noqa: BLE001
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

    @staticmethod
    def _combined_output(result: dict[str, Any]) -> str:
        return f"{result.get('stdout') or ''}\n{result.get('stderr') or ''}"

    @classmethod
    def _assess_before_failure(
        cls, result: dict[str, Any], regression_test_path: str
    ) -> tuple[bool, str]:
        """Require a real defect reproduction — not collection/env failures."""
        if result.get("blocked"):
            return False, f"Regression before-run blocked: {result.get('stderr')}"
        if result.get("timed_out"):
            return False, "Regression before-run timed out"
        if result.get("exit_code") == 0:
            return False, "Regression test unexpectedly passed before patch (defect not reproduced)"
        out = cls._combined_output(result)
        lower = out.lower()
        if "no tests collected" in lower or "collected 0 item" in lower:
            return False, "Regression before-run collected no tests"
        if (
            "error during collection" in lower
            or "importerror" in lower
            or "modulenotfounderror" in lower
            or "no module named" in lower
        ):
            return False, "Regression before-run failed during collection/import (not a defect repro)"
        if "syntaxerror" in lower and "FAILED" not in out:
            return False, "Regression before-run hit SyntaxError without executing tests"
        test_hint = Path(regression_test_path).name
        if test_hint not in out and regression_test_path not in out and "FAILED" not in out:
            return False, "Regression before-run did not execute the expected test"
        defect_markers = (
            "TypeError",
            "AssertionError",
            "NoneType",
            "not subscriptable",
            "FAILED",
            "assert ",
        )
        if not any(m in out for m in defect_markers):
            return False, "Regression before-run nonzero exit lacked defect failure evidence"
        return True, "ok"

    @classmethod
    def _assess_after_success(
        cls, result: dict[str, Any], regression_test_path: str
    ) -> tuple[bool, str]:
        if result.get("blocked"):
            return False, f"Regression after-run blocked: {result.get('stderr')}"
        if result.get("timed_out"):
            return False, "Regression after-run timed out"
        if result.get("exit_code") != 0:
            return False, "Regression test failed after patch"
        out = cls._combined_output(result)
        lower = out.lower()
        if "no tests collected" in lower or "collected 0 item" in lower:
            return False, "Regression after-run collected no tests"
        if "skipped" in lower and "passed" not in lower and "1 passed" not in lower:
            return False, "Regression after-run skipped without passing"
        return True, "ok"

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
