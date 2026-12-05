"""Operational HTTP API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import require_api_auth
from app.config.settings import get_settings
from app.integrations.sentry.webhook import verify_sentry_signature
from app.persistence.db import get_session, init_db
from app.persistence.models import (
    EvidenceRecord,
    Publication,
    RepairJob,
)
from app.workflow.controller import WorkflowController
from app.workflow.states import JobState

router = APIRouter()


class CreateRepairRequest(BaseModel):
    sentry_issue_id: str
    sentry_org: str | None = None
    sentry_project: str | None = None
    scenario_label: str | None = None
    issue_payload: dict[str, Any] | None = None


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready() -> dict[str, Any]:
    settings = get_settings()
    try:
        init_db()
        with get_session() as session:
            session.execute(select(RepairJob.id).limit(1))
        db_ok = True
    except Exception as exc:  # noqa: BLE001
        return {"status": "not_ready", "database": False, "error": str(exc)}
    return {
        "status": "ready",
        "database": db_ok,
        "execution_mode": settings.execution_mode.value,
    }


@router.post("/webhooks/sentry")
async def sentry_webhook(request: Request) -> dict[str, Any]:
    settings = get_settings()
    raw = await request.body()
    signature = request.headers.get("sentry-hook-signature") or request.headers.get(
        "sentry-app-signature"
    )
    if settings.execution_mode.value != "FIXTURE":
        if not settings.sentry_webhook_secret:
            raise HTTPException(status_code=503, detail="Webhook secret not configured")
        if not verify_sentry_signature(raw, signature, settings.sentry_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid signature")
    elif settings.sentry_webhook_secret and signature:
        if not verify_sentry_signature(raw, signature, settings.sentry_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()
    resource = request.headers.get("sentry-hook-resource", "")
    action = payload.get("action")
    delivery_id = request.headers.get("request-id")

    # Persist before ack
    init_db()
    issue = (payload.get("data") or {}).get("issue") or {}
    issue_id = str(issue.get("id") or payload.get("issue_id") or "")
    if not issue_id:
        raise HTTPException(status_code=400, detail="Missing issue id")

    org = settings.sentry_organization or "fixture-org"
    project = (
        (issue.get("project") or {}).get("slug")
        if isinstance(issue.get("project"), dict)
        else issue.get("project")
    ) or "demo-backend"

    with get_session() as session:
        wf = WorkflowController(session)
        job = wf.create_job(
            sentry_org=org,
            sentry_project=str(project),
            sentry_issue_id=issue_id,
            execution_mode=settings.execution_mode.value,
            issue_payload={"webhook": payload, "resource": resource, "action": action},
            delivery_id=delivery_id,
        )
        return {
            "accepted": True,
            "repair_id": job.id,
            "state": job.state,
            "duplicate": job.state == JobState.DUPLICATE.value,
        }


@router.post("/v1/repairs", dependencies=[Depends(require_api_auth)])
def create_repair(body: CreateRepairRequest) -> dict[str, Any]:
    settings = get_settings()
    init_db()
    with get_session() as session:
        wf = WorkflowController(session)
        job = wf.create_job(
            sentry_org=body.sentry_org or settings.sentry_organization or "fixture-org",
            sentry_project=body.sentry_project or "demo-backend",
            sentry_issue_id=body.sentry_issue_id,
            execution_mode=settings.execution_mode.value,
            issue_payload=body.issue_payload,
            scenario_label=body.scenario_label,
        )
        return {"repair_id": job.id, "state": job.state}


@router.get("/v1/repairs/{repair_id}", dependencies=[Depends(require_api_auth)])
def get_repair(repair_id: str) -> dict[str, Any]:
    init_db()
    with get_session() as session:
        job = session.get(RepairJob, repair_id)
        if not job:
            raise HTTPException(status_code=404, detail="Not found")
        pubs = session.scalars(select(Publication).where(Publication.job_id == repair_id)).all()
        return {
            "id": job.id,
            "state": job.state,
            "sentry_issue_id": job.sentry_issue_id,
            "repository_id": job.repository_id,
            "failure_reason": job.failure_reason,
            "escalation_reason": job.escalation_reason,
            "publications": [
                {
                    "branch": p.branch_name,
                    "pr_url": p.pr_url,
                    "pr_number": p.pr_number,
                    "simulated": p.simulated,
                }
                for p in pubs
            ],
        }


@router.get("/v1/repairs/{repair_id}/evidence", dependencies=[Depends(require_api_auth)])
def get_evidence(repair_id: str) -> dict[str, Any]:
    init_db()
    with get_session() as session:
        rows = session.scalars(
            select(EvidenceRecord).where(EvidenceRecord.job_id == repair_id)
        ).all()
        return {
            "repair_id": repair_id,
            "evidence": [
                {
                    "evidence_id": r.evidence_id,
                    "file_path": r.file_path,
                    "tool_origin": r.tool_origin,
                    "excerpt": (r.excerpt or "")[:2000],
                }
                for r in rows
            ],
        }


@router.get("/v1/repairs/{repair_id}/patch", dependencies=[Depends(require_api_auth)])
def get_patch(repair_id: str) -> dict[str, Any]:
    init_db()
    with get_session() as session:
        job = session.get(RepairJob, repair_id)
        if not job:
            raise HTTPException(status_code=404, detail="Not found")
        return {
            "repair_id": repair_id,
            "patch": job.candidate_patch,
            "patch_hash": job.candidate_patch_hash,
        }


@router.post("/v1/repairs/{repair_id}/cancel", dependencies=[Depends(require_api_auth)])
def cancel_repair(repair_id: str) -> dict[str, Any]:
    init_db()
    with get_session() as session:
        wf = WorkflowController(session)
        job = wf.request_cancel(repair_id)
        if not job:
            raise HTTPException(status_code=404, detail="Not found")
        return {"repair_id": job.id, "cancel_requested": job.cancel_requested, "state": job.state}
