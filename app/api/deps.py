"""API dependencies."""

from __future__ import annotations

from fastapi import Header, HTTPException

from app.config.settings import get_settings


def require_api_auth(authorization: str | None = Header(default=None)) -> None:
    settings = get_settings()
    expected = settings.api_auth_token
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    if token != expected:
        raise HTTPException(status_code=403, detail="Invalid token")
