"""Isolated repository workspaces and restricted execution.

Untrusted target code runs in Docker when sandbox_enabled.
No silent fallback to unrestricted host execution for untrusted commands.
Local git/file investigation may run on host against the disposable workspace copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config.settings import Settings
from app.logging_setup import get_logger
from app.sandbox.commands import resolve_command
from app.security.paths import resolve_safe_path

log = get_logger(__name__)


class SandboxError(RuntimeError):
    pass


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    via_docker: bool = False


@dataclass
class SandboxSession:
    session_id: str
    workspace: Path
    base_commit: str
    repo_id: str
    cleaned: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def path(self, relative: str = ".") -> Path:
        return resolve_safe_path(self.workspace, relative)


class SandboxManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.workspace_root.mkdir(parents=True, exist_ok=True)

    def docker_available(self) -> bool:
        try:
            proc = subprocess.run(
                ["docker", "info"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            return proc.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def create_from_github(
        self,
        *,
        repo_id: str,
        owner: str,
        repository: str,
        commit: str,
        token: str | None = None,
    ) -> SandboxSession:
        """Clone an authorized GitHub repository into a disposable workspace.

        Token is passed via GIT_ASKPASS helper (never embedded in the remote URL).
        """
        if not owner or not repository:
            raise SandboxError("Repository owner/name required")
        if "/" in owner or "/" in repository or ".." in owner or ".." in repository:
            raise SandboxError("Invalid repository identity")
        if not commit or commit == "HEAD":
            raise SandboxError("Immutable commit SHA required for remote acquisition")

        session_id = str(uuid.uuid4())
        workspace = self.settings.workspace_root / session_id
        if workspace.exists():
            shutil.rmtree(workspace)
        workspace.mkdir(parents=True)

        remote = f"https://github.com/{owner}/{repository}.git"
        env = os.environ.copy()
        for key in list(env):
            if any(
                s in key.upper()
                for s in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "OPENAI", "GITHUB_PRIVATE")
            ):
                # Strip ambient secrets; re-inject only what git needs below
                if key not in {"GIT_ASKPASS", "GIT_TERMINAL_PROMPT"}:
                    env.pop(key, None)

        env["GIT_TERMINAL_PROMPT"] = "0"
        clone_cmd = [
            "git",
            "-c",
            "core.symlinks=false",
            "-c",
            "core.hooksPath=/dev/null",
            "clone",
            "--no-recurse-submodules",
            remote,
            str(workspace),
        ]
        askpass: Path | None = None
        if token:
            askpass = self.settings.workspace_root / f".askpass-{session_id}.sh"
            askpass.write_text(
                "#!/bin/sh\ncase \"$1\" in\n*Username*) echo \"x-access-token\";;\n*) echo \"$GIT_ASKPASS_TOKEN\";;\nesac\n",
                encoding="utf-8",
            )
            askpass.chmod(0o700)
            env["GIT_ASKPASS"] = str(askpass)
            env["GIT_ASKPASS_TOKEN"] = token
            env["GIT_USERNAME"] = "x-access-token"
            clone_cmd = [
                "git",
                "-c",
                "credential.helper=",
                "-c",
                "core.symlinks=false",
                "-c",
                "core.hooksPath=/dev/null",
                "clone",
                "--no-recurse-submodules",
                remote,
                str(workspace),
            ]

        try:
            proc = subprocess.run(
                clone_cmd,
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
                check=False,
            )
            if proc.returncode != 0:
                raise SandboxError(f"git clone failed: {proc.stderr[:500]}")
            self._harden_git(workspace)
            self._run_git(workspace, ["checkout", "--force", commit])
            base = self._rev_parse(workspace, "HEAD")
            if base != commit and not base.startswith(commit) and not commit.startswith(base):
                raise SandboxError(f"Checked out {base}, expected {commit}")
            session = SandboxSession(
                session_id=session_id,
                workspace=workspace,
                base_commit=base,
                repo_id=repo_id,
                meta={"source": "github", "owner": owner, "repository": repository},
            )
            log.info(
                "sandbox_cloned",
                session_id=session_id,
                repo_id=repo_id,
                base=base,
                owner=owner,
                repository=repository,
            )
            return session
        finally:
            if askpass and askpass.exists():
                askpass.unlink(missing_ok=True)

    def create_from_local(
        self,
        *,
        repo_id: str,
        source_path: Path,
        commit: str | None = None,
    ) -> SandboxSession:
        if not source_path.exists():
            raise SandboxError(f"Source repository not found: {source_path}")
        session_id = str(uuid.uuid4())
        workspace = self.settings.workspace_root / session_id
        if workspace.exists():
            shutil.rmtree(workspace)
        # Copy without .git first then re-init OR copy including .git
        shutil.copytree(
            source_path,
            workspace,
            ignore=shutil.ignore_patterns(
                ".venv",
                "node_modules",
                "__pycache__",
                ".pytest_cache",
                ".env",
                ".env.*",
                "*.pem",
                "*.key",
            ),
        )
        self._ensure_git(workspace)
        base = commit or self._rev_parse(workspace, "HEAD")
        if commit and commit not in {"HEAD", ""}:
            self._run_git(workspace, ["checkout", "--force", commit])
            base = self._rev_parse(workspace, "HEAD")
        # Disable hooks / unsafe config
        self._harden_git(workspace)
        session = SandboxSession(
            session_id=session_id,
            workspace=workspace,
            base_commit=base,
            repo_id=repo_id,
        )
        log.info("sandbox_created", session_id=session_id, repo_id=repo_id, base=base)
        return session

    def clone_pristine(self, session: SandboxSession) -> SandboxSession:
        """Create a fresh sibling workspace at the same base commit."""
        source = session.workspace
        return self.create_from_local(
            repo_id=session.repo_id,
            source_path=source,
            commit=session.base_commit,
        )

    def cleanup(self, session: SandboxSession) -> None:
        if session.cleaned:
            return
        if session.workspace.exists():
            shutil.rmtree(session.workspace, ignore_errors=True)
        session.cleaned = True

    def run_command(
        self,
        session: SandboxSession,
        command: list[str],
        *,
        timeout: int | None = None,
        network: bool = False,
        require_docker: bool = True,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        if not command or not isinstance(command, list):
            raise SandboxError("Command must be a non-empty argument array")
        if any(not isinstance(c, str) for c in command):
            raise SandboxError("Command arguments must be strings")
        # Reject shell metacharacters patterns by never using shell=True
        timeout = timeout or self.settings.sandbox_timeout_seconds

        if require_docker:
            if not self.docker_available():
                raise SandboxError("Docker is required for untrusted execution but is unavailable")
            # Inside containers use image python, not host interpreter paths
            docker_cmd = [
                "python"
                if part == "{python}"
                or part.endswith("/python")
                or part.endswith("/python3")
                or part.endswith("/python3.12")
                else part
                for part in command
            ]
            docker_cmd = ["python" if p == sys.executable else p for p in docker_cmd]
            return self._run_docker(session, docker_cmd, timeout=timeout, network=network, env=env)

        command = resolve_command(command)
        # Trusted controller-only path (FIXTURE validation / investigation helpers)
        return self._run_local(session, command, timeout=timeout, env=env)

    def _run_local(
        self,
        session: SandboxSession,
        command: list[str],
        *,
        timeout: int,
        env: dict[str, str] | None,
    ) -> CommandResult:
        full_env = os.environ.copy()
        # Strip credentials
        for key in list(full_env):
            if any(
                s in key.upper()
                for s in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "OPENAI", "GITHUB_PRIVATE")
            ):
                full_env.pop(key, None)
        if env:
            full_env.update(env)
        try:
            proc = subprocess.run(
                command,
                cwd=session.workspace,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=full_env,
                check=False,
                shell=False,
            )
            return CommandResult(
                exit_code=proc.returncode,
                stdout=proc.stdout[-50_000:],
                stderr=proc.stderr[-50_000:],
                via_docker=False,
            )
        except subprocess.TimeoutExpired as exc:
            return CommandResult(
                exit_code=124,
                stdout=(exc.stdout or "")[-50_000:] if isinstance(exc.stdout, str) else "",
                stderr="TIMEOUT",
                timed_out=True,
            )

    def _run_docker(
        self,
        session: SandboxSession,
        command: list[str],
        *,
        timeout: int,
        network: bool,
        env: dict[str, str] | None,
    ) -> CommandResult:
        work = str(session.workspace.resolve())
        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none" if not network else "bridge",
            "--user",
            "65534:65534",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "--pids-limit",
            str(self.settings.sandbox_pids_limit),
            "--memory",
            self.settings.sandbox_memory_limit,
            "--cpus",
            str(self.settings.sandbox_cpu_limit),
            "-v",
            f"{work}:/workspace:rw",
            "-w",
            "/workspace",
        ]
        # Safe defaults for Python test targets
        docker_cmd.extend(["-e", "PYTHONPATH=/workspace/src:/workspace", "-e", "PYTHONDONTWRITEBYTECODE=1"])
        # Do not pass host secrets
        if env:
            for k, v in env.items():
                if any(s in k.upper() for s in ("TOKEN", "SECRET", "PASSWORD", "API_KEY")):
                    continue
                docker_cmd.extend(["-e", f"{k}={v}"])
        docker_cmd.append(self.settings.sandbox_image)
        docker_cmd.extend(command)
        try:
            proc = subprocess.run(
                docker_cmd,
                capture_output=True,
                text=True,
                timeout=timeout + 30,
                check=False,
                shell=False,
            )
            return CommandResult(
                exit_code=proc.returncode,
                stdout=proc.stdout[-50_000:],
                stderr=proc.stderr[-50_000:],
                via_docker=True,
            )
        except subprocess.TimeoutExpired:
            return CommandResult(
                exit_code=124, stdout="", stderr="DOCKER_TIMEOUT", timed_out=True, via_docker=True
            )

    def _ensure_git(self, workspace: Path) -> None:
        if not (workspace / ".git").exists():
            self._run_git(workspace, ["init"])
            self._run_git(workspace, ["add", "-A"])
            self._run_git(
                workspace,
                [
                    "-c",
                    "user.email=autofix@local",
                    "-c",
                    "user.name=Autofix",
                    "commit",
                    "-m",
                    "fixture baseline",
                    "--allow-empty",
                ],
            )

    def _harden_git(self, workspace: Path) -> None:
        # Prevent hooks from executing
        hooks = workspace / ".git" / "hooks"
        if hooks.exists():
            for hook in hooks.iterdir():
                if hook.is_file():
                    hook.chmod(0o644)
                    hook.write_text("# disabled by sentry-autofix-agent\n", encoding="utf-8")
        self._run_git(workspace, ["config", "core.hooksPath", "/dev/null"])
        self._run_git(workspace, ["config", "core.symlinks", "false"])

    def _run_git(self, workspace: Path, args: list[str]) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise SandboxError(f"git {' '.join(args)} failed: {proc.stderr}")
        return proc.stdout.strip()

    def _rev_parse(self, workspace: Path, rev: str) -> str:
        return self._run_git(workspace, ["rev-parse", rev])
