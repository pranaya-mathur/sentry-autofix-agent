"""Independent validation artifact with integrity hashing."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class ValidationArtifact(BaseModel):
    repair_execution_id: str
    sentry_issue_id: str
    repository_id: str
    target_branch: str
    base_commit_sha: str
    candidate_patch_sha256: str
    regression_test_hash: str | None = None
    policy_version: str = "1"
    modified_source_files: list[str] = Field(default_factory=list)
    modified_test_files: list[str] = Field(default_factory=list)
    source_lines_added_deleted: int = 0
    before_test_result: dict[str, Any] = Field(default_factory=dict)
    after_test_result: dict[str, Any] = Field(default_factory=dict)
    existing_test_results: dict[str, Any] = Field(default_factory=dict)
    static_analysis_results: dict[str, Any] = Field(default_factory=dict)
    security_check_results: dict[str, Any] = Field(default_factory=dict)
    sandbox_metadata: dict[str, Any] = Field(default_factory=dict)
    validation_timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    passed: bool = False
    failure_reasons: list[str] = Field(default_factory=list)

    def canonical_bytes(self) -> bytes:
        payload = self.model_dump()
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        digest = self.sha256()
        path = directory / f"validation-{self.repair_execution_id}-{digest[:12]}.json"
        path.write_bytes(self.canonical_bytes())
        (directory / f"{path.name}.sha256").write_text(digest, encoding="utf-8")
        return path

    @classmethod
    def load_and_verify(cls, path: Path) -> ValidationArtifact:
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        sidecar = Path(str(path) + ".sha256")
        if sidecar.exists():
            expected = sidecar.read_text(encoding="utf-8").strip()
            if not hmac.compare_digest(digest, expected):
                raise ValueError("Validation artifact hash mismatch")
        return cls.model_validate_json(raw)
