"""Developer CLI for sentry-autofix-agent."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.json import JSON
from sqlalchemy import select

from app.config.settings import ExecutionMode, get_settings, reset_settings_cache
from app.logging_setup import configure_logging
from app.persistence.db import get_session, init_db
from app.persistence.models import Publication, RepairJob, ValidationArtifactRecord
from app.workflow.controller import WorkflowController
from app.workflow.pipeline import RepairPipeline

app = typer.Typer(
    name="sentry-autofix",
    help="Autonomous Sentry-to-PR bug fixing agent (human review required).",
    no_args_is_help=True,
)
console = Console()


@app.command()
def doctor() -> None:
    """Environment and dependency checks."""
    settings = get_settings()
    configure_logging(settings.log_level)
    checks: list[tuple[str, bool, str]] = []

    py = sys.version.split()[0]
    checks.append(("python", py.startswith("3.12") or py.startswith("3.13"), f"Python {py}"))

    for cmd, label in [(["git", "--version"], "git"), (["rg", "--version"], "ripgrep")]:
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, check=False)
            checks.append((label, out.returncode == 0, out.stdout.strip() or out.stderr.strip()))
        except FileNotFoundError:
            checks.append((label, False, "not found"))

    try:
        out = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=10)
        checks.append(
            ("docker", out.returncode == 0, "available" if out.returncode == 0 else "unavailable")
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(("docker", False, str(exc)))

    repo_cfg = Path(settings.repository_config_path)
    checks.append(("repository_config", repo_cfg.exists(), str(repo_cfg)))

    mode_errors = settings.validate_for_mode()
    checks.append(
        (
            "mode_config",
            len(mode_errors) == 0,
            settings.execution_mode.value if not mode_errors else "; ".join(mode_errors),
        )
    )

    failed = False
    for name, ok, detail in checks:
        status = "OK" if ok else "FAIL"
        if not ok:
            failed = True
        console.print(
            f"[{'green' if ok else 'red'}]{status}[/{'green' if ok else 'red'}] {name}: {detail}"
        )
    raise typer.Exit(1 if failed else 0)


@app.command("config-validate")
def config_validate() -> None:
    """Validate configuration for the current execution mode."""
    reset_settings_cache()
    settings = get_settings()
    errors = settings.validate_for_mode()
    if errors:
        for e in errors:
            console.print(f"[red]ERROR[/red] {e}")
        raise typer.Exit(1)
    console.print(f"[green]OK[/green] mode={settings.execution_mode.value}")


@app.command()
def demo(
    scenario: str = typer.Option("null_reference", help="Fixture scenario label"),
) -> None:
    """Run a deterministic FIXTURE end-to-end demo."""
    import os

    os.environ["EXECUTION_MODE"] = "FIXTURE"
    reset_settings_cache()
    settings = get_settings()
    settings.execution_mode = ExecutionMode.FIXTURE
    configure_logging(settings.log_level)
    settings.ensure_directories()
    init_db()

    import copy
    import uuid

    from app.integrations.sentry.client import FixtureSentryClient
    from app.integrations.sentry.normalize import normalize_issue_event
    from fixtures.sentry_payloads import SCENARIO_ISSUES

    bundle = copy.deepcopy(SCENARIO_ISSUES.get(scenario) or SCENARIO_ISSUES["null_reference"])
    # Unique issue id per demo run to avoid durable fingerprint collisions
    bundle["issue"]["id"] = f"{bundle['issue']['id']}-{uuid.uuid4().hex[:8]}"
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
        pubs = session.scalars(select(Publication).where(Publication.job_id == job.id)).all()
        console.print(f"Repair ID: {job.id}")
        console.print(f"State: {job.state}")
        if job.candidate_patch:
            console.print("\nCandidate patch:\n")
            console.print(job.candidate_patch)
        if pubs:
            console.print("\nPublication (SIMULATED in FIXTURE mode):")
            console.print(JSON(json.dumps(pubs[0].payload or {}, indent=2)))
        if job.state != "AWAITING_HUMAN_REVIEW" and scenario == "null_reference":
            console.print(
                f"[red]Demo did not reach AWAITING_HUMAN_REVIEW ({job.state}): {job.failure_reason or job.escalation_reason}[/red]"
            )
            raise typer.Exit(1)
        console.print("[green]Demo complete[/green]")


@app.command("repair-run")
def repair_run(
    issue: str = typer.Option(..., "--issue", help="Sentry issue ID"),
    mode: str | None = typer.Option(None, help="FIXTURE|DRY_RUN|LIVE"),
    org: str | None = typer.Option(None),
    project: str | None = typer.Option(None),
    scenario: str | None = typer.Option(None),
) -> None:
    """Submit and synchronously process one repair job."""
    import os

    if mode:
        os.environ["EXECUTION_MODE"] = mode.upper()
        reset_settings_cache()
    settings = get_settings()
    errors = settings.validate_for_mode()
    if errors:
        for e in errors:
            console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    configure_logging(settings.log_level)
    settings.ensure_directories()
    init_db()

    with get_session() as session:
        wf = WorkflowController(session)
        # Prefer explicit CLI flags; otherwise leave project empty so normalize
        # uses the issue payload's project slug (required for DRY_RUN/LIVE mapping).
        default_project = (
            "demo-backend" if settings.execution_mode == ExecutionMode.FIXTURE else ""
        )
        job = wf.create_job(
            sentry_org=org or settings.sentry_organization or "fixture-org",
            sentry_project=project or default_project,
            sentry_issue_id=issue,
            execution_mode=settings.execution_mode.value,
            scenario_label=scenario,
        )
        pipeline = RepairPipeline(settings=settings, session=session)
        job = pipeline.process(job)
        console.print({"repair_id": job.id, "state": job.state})
        if job.escalation_reason or job.failure_reason:
            console.print(
                {
                    "escalation_reason": job.escalation_reason,
                    "failure_reason": job.failure_reason,
                }
            )


@app.command("repair-status")
def repair_status(repair_id: str) -> None:
    init_db()
    with get_session() as session:
        job = session.get(RepairJob, repair_id)
        if not job:
            console.print("[red]Not found[/red]")
            raise typer.Exit(1)
        console.print(
            {
                "id": job.id,
                "state": job.state,
                "failure_reason": job.failure_reason,
                "escalation_reason": job.escalation_reason,
            }
        )


@app.command("patch-show")
def patch_show(repair_id: str) -> None:
    init_db()
    with get_session() as session:
        job = session.get(RepairJob, repair_id)
        if not job or not job.candidate_patch:
            console.print("[red]No patch[/red]")
            raise typer.Exit(1)
        console.print(job.candidate_patch)


@app.command("validate-show")
def validate_show(repair_id: str) -> None:
    init_db()
    with get_session() as session:
        row = session.scalars(
            select(ValidationArtifactRecord).where(ValidationArtifactRecord.job_id == repair_id)
        ).first()
        if not row:
            console.print("[red]No validation artifact[/red]")
            raise typer.Exit(1)
        console.print(JSON(json.dumps(row.payload, indent=2)))


if __name__ == "__main__":
    app()
