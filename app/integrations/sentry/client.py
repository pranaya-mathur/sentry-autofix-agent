"""Sentry REST API client (HTTPX).

Verified endpoint patterns against Sentry API docs:
- GET /api/0/issues/{issue_id}/
- GET /api/0/issues/{issue_id}/events/latest/
- GET /api/0/issues/{issue_id}/events/
- GET /api/0/organizations/{org}/issues/{issue_id}/
"""

from __future__ import annotations

from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter


class SentryClientError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class SentryRateLimitError(SentryClientError):
    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class SentryClient:
    def __init__(
        self,
        *,
        base_url: str = "https://sentry.io/api/0",
        token: str,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not token:
            raise SentryClientError("Sentry API token is required")
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> SentryClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._client.request(method, path, **kwargs)
        if response.status_code in (401, 403):
            raise SentryClientError(
                f"Sentry auth failed: {response.status_code}",
                status_code=response.status_code,
            )
        if response.status_code == 404:
            raise SentryClientError("Sentry resource not found", status_code=404)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            raise SentryRateLimitError(
                "Sentry rate limited",
                retry_after=float(retry_after) if retry_after else None,
            )
        if response.status_code >= 500:
            raise SentryClientError(
                f"Sentry server error: {response.status_code}",
                status_code=response.status_code,
            )
        response.raise_for_status()
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    @retry(
        retry=retry_if_exception_type((httpx.TransportError, SentryRateLimitError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential_jitter(initial=1, max=20),
        reraise=True,
    )
    def get_issue(self, issue_id: str) -> dict[str, Any]:
        return self._request("GET", f"/issues/{issue_id}/")

    @retry(
        retry=retry_if_exception_type((httpx.TransportError, SentryRateLimitError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential_jitter(initial=1, max=20),
        reraise=True,
    )
    def get_latest_event(self, issue_id: str) -> dict[str, Any]:
        return self._request("GET", f"/issues/{issue_id}/events/latest/")

    def get_events(self, issue_id: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self._request("GET", f"/issues/{issue_id}/events/", params={"limit": limit})
        if isinstance(data, list):
            return data
        return []

    def fetch_issue_bundle(self, issue_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        issue = self.get_issue(issue_id)
        try:
            event = self.get_latest_event(issue_id)
        except SentryClientError as exc:
            if exc.status_code == 404:
                events = self.get_events(issue_id, limit=1)
                event = events[0] if events else None
            else:
                raise
        return issue, event


class FixtureSentryClient:
    """In-memory Sentry transport for FIXTURE mode."""

    def __init__(self, issues: dict[str, dict[str, Any]] | None = None) -> None:
        self.issues = issues or {}

    def get_issue(self, issue_id: str) -> dict[str, Any]:
        if issue_id not in self.issues:
            raise SentryClientError("not found", status_code=404)
        return self.issues[issue_id]["issue"]

    def get_latest_event(self, issue_id: str) -> dict[str, Any]:
        if issue_id not in self.issues:
            raise SentryClientError("not found", status_code=404)
        return self.issues[issue_id]["event"]

    def get_events(self, issue_id: str, *, limit: int = 5) -> list[dict[str, Any]]:
        event = self.get_latest_event(issue_id)
        return [event][:limit]

    def fetch_issue_bundle(self, issue_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        return self.get_issue(issue_id), self.get_latest_event(issue_id)

    def close(self) -> None:
        return None
