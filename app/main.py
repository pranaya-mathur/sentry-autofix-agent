"""FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.config.settings import get_settings
from app.logging_setup import configure_logging, get_logger
from app.persistence.db import init_db

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    settings.ensure_directories()
    init_db()
    log.info(
        "app_started",
        mode=settings.execution_mode.value,
        env=settings.app_env,
    )
    yield


app = FastAPI(
    title="Sentry Autofix Agent",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(router)
