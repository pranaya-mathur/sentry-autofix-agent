"""Canonical application configuration via Pydantic Settings."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ExecutionMode(StrEnum):
    FIXTURE = "FIXTURE"
    DRY_RUN = "DRY_RUN"
    LIVE = "LIVE"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    execution_mode: ExecutionMode = ExecutionMode.FIXTURE
    log_level: str = "INFO"
    api_auth_token: str = "dev-api-token-change-me"

    # Prefer SQLite for FIXTURE local runs without Postgres.
    # Postgres example: postgresql+psycopg://autofix:autofix@localhost:5432/autofix
    database_url: str = "sqlite+pysqlite:///.data/autofix.db"

    sentry_base_url: str = "https://sentry.io/api/0"
    sentry_organization: str = ""
    sentry_api_token: str = ""
    sentry_webhook_secret: str = ""

    github_app_id: str = ""
    github_installation_id: str = ""
    github_private_key_path: str = ""
    github_token: str = ""  # optional PAT/fine-grained token alternative to GitHub App
    github_api_base_url: str = "https://api.github.com"

    llm_provider: str = "openai"
    llm_model: str = "gpt-4.1"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"

    max_model_requests: int = 20
    max_tool_calls: int = 40
    max_repair_attempts: int = 2
    max_investigation_seconds: int = 600
    max_job_seconds: int = 1800
    token_budget: int = 200000
    cost_ceiling_usd: float | None = None

    sandbox_enabled: bool = True
    sandbox_image: str = "sentry-autofix-sandbox:py312"
    sandbox_cpu_limit: float = 1.0
    sandbox_memory_limit: str = "512m"
    sandbox_pids_limit: int = 128
    sandbox_timeout_seconds: int = 300
    workspace_root: Path = Path("./workspaces")
    artifact_root: Path = Path("./artifacts")
    artifact_retention_days: int = 14

    repository_config_path: Path = Path("./config/repositories.yaml")
    policy_dir: Path = Path("./policies")

    live_execution_authorized: bool = False

    worker_poll_interval_seconds: float = 1.0
    worker_lease_seconds: int = 120
    worker_id: str = Field(default="worker-1")

    @field_validator("execution_mode", mode="before")
    @classmethod
    def _normalize_mode(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.upper()
        return v

    @field_validator("cost_ceiling_usd", mode="before")
    @classmethod
    def _empty_cost_to_none(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and v.strip() == ""):
            return None
        return v

    def validate_for_mode(self) -> list[str]:
        """Return list of configuration errors for the current execution mode."""
        errors: list[str] = []
        mode = self.execution_mode

        if mode == ExecutionMode.FIXTURE:
            return errors

        if mode in (ExecutionMode.DRY_RUN, ExecutionMode.LIVE):
            if not self.openai_api_key and self.llm_provider == "openai":
                errors.append("OPENAI_API_KEY is required for DRY_RUN/LIVE")
            if not self.sentry_api_token:
                errors.append("SENTRY_API_TOKEN is required for DRY_RUN/LIVE")
            if not self.sentry_organization:
                errors.append("SENTRY_ORGANIZATION is required for DRY_RUN/LIVE")

        if mode == ExecutionMode.LIVE:
            if not self.live_execution_authorized:
                errors.append("LIVE_EXECUTION_AUTHORIZED must be true for LIVE mode remote writes")
            has_token = bool(self.github_token.strip())
            has_app = bool(
                self.github_app_id
                and self.github_installation_id
                and self.github_private_key_path
                and Path(self.github_private_key_path).expanduser().exists()
            )
            if not has_token and not has_app:
                errors.append(
                    "LIVE requires GITHUB_TOKEN or GitHub App "
                    "(GITHUB_APP_ID + GITHUB_INSTALLATION_ID + GITHUB_PRIVATE_KEY_PATH)"
                )
            if not self.sentry_webhook_secret:
                # Webhook secret optional for CLI-triggered live repairs, warn-level only
                pass

        return errors

    def allow_remote_writes(self) -> bool:
        return self.execution_mode == ExecutionMode.LIVE and self.live_execution_authorized

    def ensure_directories(self) -> None:
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        Path(".data").mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
