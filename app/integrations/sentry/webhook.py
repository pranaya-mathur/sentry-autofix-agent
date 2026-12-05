"""Sentry webhook signature verification.

Contract (Sentry Integration Platform docs):
HMAC-SHA256 hex digest of the exact raw request body bytes using the
integration Client Secret. Header: Sentry-Hook-Signature (or Sentry-App-Signature).
"""

from __future__ import annotations

import hashlib
import hmac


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
