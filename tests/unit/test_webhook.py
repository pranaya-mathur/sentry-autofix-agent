from __future__ import annotations

import hashlib
import hmac

from app.integrations.sentry.webhook import verify_sentry_signature


def test_valid_webhook_signature():
    secret = "client-secret"
    body = b'{"action":"created"}'
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_sentry_signature(body, sig, secret)


def test_invalid_webhook_signature():
    assert not verify_sentry_signature(b"{}", "deadbeef", "secret")


def test_missing_signature():
    assert not verify_sentry_signature(b"{}", None, "secret")
