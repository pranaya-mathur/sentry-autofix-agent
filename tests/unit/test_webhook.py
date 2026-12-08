from __future__ import annotations

import hashlib
import hmac

from app.integrations.sentry.webhook import (
    evaluate_webhook_acceptance,
    parse_webhook_issue_ref,
    verify_sentry_signature,
)


def test_valid_webhook_signature():
    secret = "client-secret"
    body = b'{"action":"created"}'
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_sentry_signature(body, sig, secret)


def test_invalid_webhook_signature():
    assert not verify_sentry_signature(b"{}", "deadbeef", "secret")


def test_missing_signature():
    assert not verify_sentry_signature(b"{}", None, "secret")


def test_parse_issue_created_ref():
    payload = {
        "action": "created",
        "data": {
            "issue": {
                "id": "123",
                "project": {"slug": "autofix-test-target"},
                "url": "https://sentry.io/api/0/organizations/mobcoder-j0/issues/123/",
                "tags": [{"key": "environment", "value": "staging"}],
            }
        },
    }
    ref = parse_webhook_issue_ref(payload=payload, resource="issue")
    assert ref.issue_id == "123"
    assert ref.project_slug == "autofix-test-target"
    assert ref.organization_slug == "mobcoder-j0"
    assert ref.environment == "staging"
    assert ref.action == "created"


def test_accept_issue_created():
    ref = parse_webhook_issue_ref(
        payload={
            "action": "created",
            "data": {
                "issue": {
                    "id": "1",
                    "project": {"slug": "autofix-test-target"},
                    "url": "https://sentry.io/api/0/organizations/mobcoder-j0/issues/1/",
                    "environment": "staging",
                }
            },
        },
        resource="issue",
    )
    decision = evaluate_webhook_acceptance(
        ref=ref,
        expected_organization="mobcoder-j0",
        allowed_projects={"autofix-test-target"},
        allowed_environments={"staging"},
    )
    assert decision.accepted and not decision.ignored


def test_ignore_unsupported_event():
    ref = parse_webhook_issue_ref(
        payload={"action": "resolved", "data": {"issue": {"id": "1", "project": {"slug": "p"}}}},
        resource="issue",
    )
    decision = evaluate_webhook_acceptance(
        ref=ref,
        expected_organization="mobcoder-j0",
        allowed_projects={"p"},
        allowed_environments={"staging"},
    )
    assert decision.ignored and decision.reason == "unsupported_webhook_event"


def test_reject_unexpected_organization():
    ref = parse_webhook_issue_ref(
        payload={
            "action": "created",
            "data": {
                "issue": {
                    "id": "1",
                    "project": {"slug": "autofix-test-target"},
                    "url": "https://sentry.io/api/0/organizations/other-org/issues/1/",
                }
            },
        },
        resource="issue",
    )
    decision = evaluate_webhook_acceptance(
        ref=ref,
        expected_organization="mobcoder-j0",
        allowed_projects={"autofix-test-target"},
        allowed_environments={"staging"},
    )
    assert not decision.accepted and decision.http_status == 403
    assert decision.reason == "unexpected_organization"


def test_reject_unauthorized_project():
    ref = parse_webhook_issue_ref(
        payload={
            "action": "created",
            "data": {
                "issue": {
                    "id": "1",
                    "project": {"slug": "other-project"},
                    "url": "https://sentry.io/api/0/organizations/mobcoder-j0/issues/1/",
                }
            },
        },
        resource="issue",
    )
    decision = evaluate_webhook_acceptance(
        ref=ref,
        expected_organization="mobcoder-j0",
        allowed_projects={"autofix-test-target"},
        allowed_environments={"staging"},
    )
    assert decision.reason == "unauthorized_project"


def test_reject_non_staging_environment():
    ref = parse_webhook_issue_ref(
        payload={
            "action": "created",
            "data": {
                "issue": {
                    "id": "1",
                    "project": {"slug": "autofix-test-target"},
                    "url": "https://sentry.io/api/0/organizations/mobcoder-j0/issues/1/",
                    "environment": "production",
                }
            },
        },
        resource="issue",
    )
    decision = evaluate_webhook_acceptance(
        ref=ref,
        expected_organization="mobcoder-j0",
        allowed_projects={"autofix-test-target"},
        allowed_environments={"staging"},
    )
    assert decision.reason == "environment_not_allowed"
