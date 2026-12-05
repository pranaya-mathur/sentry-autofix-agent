from __future__ import annotations

from pathlib import Path

import pytest

from app.config.settings import reset_settings_cache
from app.persistence.db import init_db


@pytest.fixture(autouse=True)
def _fixture_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EXECUTION_MODE", "FIXTURE")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("WORKSPACE_ROOT", str(tmp_path / "workspaces"))
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.setenv("REPOSITORY_CONFIG_PATH", "config/repositories.yaml")
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    reset_settings_cache()
    init_db()
    yield
    reset_settings_cache()
