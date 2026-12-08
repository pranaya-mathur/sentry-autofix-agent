from __future__ import annotations

import hashlib
import hmac

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.integration
def test_health_and_repair_auth():
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    denied = client.post("/v1/repairs", json={"sentry_issue_id": "1"})
    assert denied.status_code in (401, 403)
    ok = client.post(
        "/v1/repairs",
        json={"sentry_issue_id": "1", "scenario_label": "null_reference"},
        headers={"Authorization": "Bearer test-token"},
    )
    assert ok.status_code == 200
    assert "repair_id" in ok.json()


@pytest.mark.integration
def test_webhook_signature_enforced(monkeypatch):
    monkeypatch.setenv("EXECUTION_MODE", "DRY_RUN")
    monkeypatch.setenv("SENTRY_WEBHOOK_SECRET", "whsec")
    monkeypatch.setenv("SENTRY_API_TOKEN", "x")
    monkeypatch.setenv("SENTRY_ORGANIZATION", "fixture-org")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    from app.config.settings import reset_settings_cache

    reset_settings_cache()
    client = TestClient(app)
    body = (
        b'{"action":"created","data":{"issue":{"id":"7","project":{"slug":"demo-backend"},'
        b'"url":"https://sentry.io/api/0/organizations/fixture-org/issues/7/",'
        b'"environment":"staging"}}}'
    )
    bad = client.post(
        "/webhooks/sentry",
        content=body,
        headers={"Content-Type": "application/json", "Sentry-Hook-Signature": "nope"},
    )
    assert bad.status_code == 401
    sig = hmac.new(b"whsec", body, hashlib.sha256).hexdigest()
    good = client.post(
        "/webhooks/sentry",
        content=body,
        headers={
            "Content-Type": "application/json",
            "Sentry-Hook-Signature": sig,
            "Sentry-Hook-Resource": "issue",
            "Request-ID": "delivery-test-1",
        },
    )
    assert good.status_code == 200
    assert good.json()["accepted"] is True

    # Unsupported event is ignored (no new job required).
    ignored_body = b'{"action":"resolved","data":{"issue":{"id":"7","project":{"slug":"demo-backend"}}}}'
    ignored_sig = hmac.new(b"whsec", ignored_body, hashlib.sha256).hexdigest()
    ignored = client.post(
        "/webhooks/sentry",
        content=ignored_body,
        headers={
            "Content-Type": "application/json",
            "Sentry-Hook-Signature": ignored_sig,
            "Sentry-Hook-Resource": "issue",
        },
    )
    assert ignored.status_code == 200
    assert ignored.json()["ignored"] is True

    # Unauthorized project rejected.
    bad_project = (
        b'{"action":"created","data":{"issue":{"id":"8","project":{"slug":"nope"},'
        b'"url":"https://sentry.io/api/0/organizations/fixture-org/issues/8/"}}}'
    )
    bad_project_sig = hmac.new(b"whsec", bad_project, hashlib.sha256).hexdigest()
    denied = client.post(
        "/webhooks/sentry",
        content=bad_project,
        headers={
            "Content-Type": "application/json",
            "Sentry-Hook-Signature": bad_project_sig,
            "Sentry-Hook-Resource": "issue",
        },
    )
    assert denied.status_code == 403
