"""Sentry webhook signature verification and acceptance helpers.

Contract (Sentry Integration Platform docs):
HMAC-SHA256 hex digest of the exact raw request body bytes using the
integration Client Secret. Header: Sentry-Hook-Signature (or Sentry-App-Signature).

Issue creation events arrive as:
- Header ``Sentry-Hook-Resource: issue``
- Body ``action: created``
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse


def verify_sentry_signature(
    raw_body: bytes,
    signature: str | None,
    secret: str,
) -> bool:
    if not secret or not signature:
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    received = signature.strip()
    return hmac.compare_digest(expected, received)


_ORG_FROM_URL = re.compile(
    r"/organizations/(?P<org>[^/]+)/",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class WebhookIssueRef:
    issue_id: str
    project_slug: str | None
    organization_slug: str | None
    environment: str | None
    action: str | None
    resource: str


def _project_slug(issue: dict[str, Any]) -> str | None:
    project = issue.get("project")
    if isinstance(project, dict):
        slug = project.get("slug")
        return str(slug) if slug else None
    if isinstance(project, str) and project:
        return project
    return None


def _organization_slug(issue: dict[str, Any], payload: dict[str, Any]) -> str | None:
    for key in ("organization", "org"):
        raw = issue.get(key) or payload.get(key)
        if isinstance(raw, dict) and raw.get("slug"):
            return str(raw["slug"])
        if isinstance(raw, str) and raw:
            return raw
    for url_key in ("url", "permalink", "web_url"):
        url = issue.get(url_key)
        if isinstance(url, str):
            match = _ORG_FROM_URL.search(urlparse(url).path)
            if match:
                return match.group("org")
    return None


def _environment(issue: dict[str, Any], payload: dict[str, Any]) -> str | None:
    for source in (issue, payload.get("data") or {}, payload):
        if not isinstance(source, dict):
            continue
        env = source.get("environment")
        if isinstance(env, str) and env:
            return env
        tags = source.get("tags")
        if isinstance(tags, list):
            for tag in tags:
                if isinstance(tag, dict) and tag.get("key") == "environment" and tag.get("value"):
                    return str(tag["value"])
        if isinstance(tags, dict) and tags.get("environment"):
            return str(tags["environment"])
    return None


def parse_webhook_issue_ref(
    *,
    payload: dict[str, Any],
    resource: str,
) -> WebhookIssueRef:
    issue = (payload.get("data") or {}).get("issue") or {}
    if not isinstance(issue, dict):
        issue = {}
    issue_id = str(issue.get("id") or payload.get("issue_id") or "")
    return WebhookIssueRef(
        issue_id=issue_id,
        project_slug=_project_slug(issue),
        organization_slug=_organization_slug(issue, payload),
        environment=_environment(issue, payload),
        action=payload.get("action") if isinstance(payload.get("action"), str) else None,
        resource=resource or "",
    )


@dataclass(frozen=True)
class WebhookAcceptance:
    accepted: bool
    ignored: bool
    reason: str
    http_status: int


def evaluate_webhook_acceptance(
    *,
    ref: WebhookIssueRef,
    expected_organization: str,
    allowed_projects: set[str],
    allowed_environments: set[str],
) -> WebhookAcceptance:
    """Apply V1 unattended gates before persisting a repair job."""
    resource = (ref.resource or "").strip().lower()
    action = (ref.action or "").strip().lower()

    # Unsupported / non-issue.created events: acknowledge without creating jobs.
    if resource != "issue" or action != "created":
        return WebhookAcceptance(
            accepted=False,
            ignored=True,
            reason="unsupported_webhook_event",
            http_status=200,
        )

    if not ref.issue_id:
        return WebhookAcceptance(
            accepted=False,
            ignored=False,
            reason="missing_issue_id",
            http_status=400,
        )

    expected_org = (expected_organization or "").strip().lower()
    if expected_org:
        if ref.organization_slug and ref.organization_slug.strip().lower() != expected_org:
            return WebhookAcceptance(
                accepted=False,
                ignored=False,
                reason="unexpected_organization",
                http_status=403,
            )

    project = (ref.project_slug or "").strip()
    if not project:
        return WebhookAcceptance(
            accepted=False,
            ignored=False,
            reason="missing_project",
            http_status=400,
        )
    if allowed_projects and project not in allowed_projects:
        return WebhookAcceptance(
            accepted=False,
            ignored=False,
            reason="unauthorized_project",
            http_status=403,
        )

    # Environment may be absent on issue.created; reject only when present and disallowed.
    if ref.environment and allowed_environments:
        if ref.environment not in allowed_environments:
            return WebhookAcceptance(
                accepted=False,
                ignored=False,
                reason="environment_not_allowed",
                http_status=403,
            )

    return WebhookAcceptance(
        accepted=True,
        ignored=False,
        reason="ok",
        http_status=200,
    )
