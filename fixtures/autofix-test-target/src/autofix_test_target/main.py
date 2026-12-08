"""Lightweight FastAPI test target instrumented with Sentry.

This application is intentionally separate from the Autofix Agent.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import sentry_sdk
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sentry_sdk.integrations.logging import LoggingIntegration

from autofix_test_target.users import get_display_name, get_preference

_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env")

sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN"),
    environment=os.getenv("SENTRY_ENVIRONMENT", "staging"),
    release=os.getenv("SENTRY_RELEASE", "autofix-test-target@1.1.0"),
    traces_sample_rate=1.0,
    data_collection={
        "user_info": False,
    },
    integrations=[LoggingIntegration(level=logging.INFO)],
)

app = FastAPI(title="Autofix Test Target", version="1.1.0")


class UserPayload(BaseModel):
    name: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/users/{user_id}/display-name")
def user_display_name(user_id: str) -> dict[str, str]:
    """Realistic defect path: lookup returns None for unknown users."""
    user = None if user_id == "missing" else {"name": f"user-{user_id}"}
    return {"display_name": get_display_name(user)}


@app.post("/users/display-name")
def post_display_name(payload: UserPayload) -> dict[str, str]:
    if payload.name is None:
        return {"display_name": get_display_name(None)}
    return {"display_name": get_display_name({"name": payload.name})}


@app.get("/users/{user_id}/preferences/{key}")
def user_preference(user_id: str, key: str) -> dict[str, Any]:
    """Preference path: guest users have an empty preference map."""
    prefs = {"theme": "dark"} if user_id != "guest" else {}
    return {"value": get_preference(prefs, key)}


@app.get("/sentry-debug")
def sentry_debug() -> None:
    """Explicit verification endpoint (docs-recommended)."""
    _ = 1 / 0
    raise HTTPException(status_code=500, detail="unreachable")
