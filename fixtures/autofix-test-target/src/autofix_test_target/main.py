"""Lightweight FastAPI test target instrumented with Sentry.

This application is intentionally separate from the Autofix Agent.
"""

from __future__ import annotations

import os
from pathlib import Path

import logging

import sentry_sdk
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sentry_sdk.integrations.logging import LoggingIntegration

from autofix_test_target.users import get_display_name

# Load local .env next to the project root (not committed).
_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env")

sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN"),
    environment=os.getenv("SENTRY_ENVIRONMENT", "staging"),
    release=os.getenv("SENTRY_RELEASE", "autofix-test-target@1.0.0"),
    traces_sample_rate=1.0,  # staging/demo: capture all traces; lower in production
    data_collection={
        "user_info": False,
    },
    integrations=[LoggingIntegration(level=logging.INFO)],
    _experiments={"agent_setup_complete": True},
)

app = FastAPI(title="Autofix Test Target", version="1.0.0")


class UserPayload(BaseModel):
    name: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/users/{user_id}/display-name")
def user_display_name(user_id: str) -> dict[str, str]:
    """Realistic defect path: lookup returns None for unknown users."""
    # Simulate a missing user record (None) — triggers TypeError in get_display_name
    user = None if user_id == "missing" else {"name": f"user-{user_id}"}
    return {"display_name": get_display_name(user)}


@app.post("/users/display-name")
def post_display_name(payload: UserPayload) -> dict[str, str]:
    if payload.name is None:
        # Force the same None-user defect via request body
        return {"display_name": get_display_name(None)}
    return {"display_name": get_display_name({"name": payload.name})}


@app.get("/sentry-debug")
def sentry_debug() -> None:
    """Explicit verification endpoint (docs-recommended)."""
    _ = 1 / 0
    raise HTTPException(status_code=500, detail="unreachable")
