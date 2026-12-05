"""GitHub App authentication: JWT + installation access tokens."""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import jwt


class GitHubAppAuth:
    def __init__(
        self,
        *,
        app_id: str,
        private_key_pem: str,
        installation_id: str,
        api_base_url: str = "https://api.github.com",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.app_id = app_id
        self.private_key_pem = private_key_pem
        self.installation_id = installation_id
        self.api_base_url = api_base_url.rstrip("/")
        self._transport = transport
        self._token: str | None = None
        self._token_expires_at: float = 0

    @classmethod
    def from_key_file(
        cls,
        *,
        app_id: str,
        private_key_path: str,
        installation_id: str,
        api_base_url: str = "https://api.github.com",
        transport: httpx.BaseTransport | None = None,
    ) -> GitHubAppAuth:
        pem = Path(private_key_path).expanduser().read_text(encoding="utf-8")
        return cls(
            app_id=app_id,
            private_key_pem=pem,
            installation_id=installation_id,
            api_base_url=api_base_url,
            transport=transport,
        )

    def create_jwt(self) -> str:
        now = int(time.time())
        payload = {
            "iat": now - 60,
            "exp": now + 9 * 60,
            "iss": self.app_id,
        }
        return jwt.encode(payload, self.private_key_pem, algorithm="RS256")

    def get_installation_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token
        token_jwt = self.create_jwt()
        with httpx.Client(
            base_url=self.api_base_url,
            headers={
                "Authorization": f"Bearer {token_jwt}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            transport=self._transport,
            timeout=30.0,
        ) as client:
            resp = client.post(f"/app/installations/{self.installation_id}/access_tokens")
            resp.raise_for_status()
            data = resp.json()
            self._token = data["token"]
            # Default 1 hour
            self._token_expires_at = time.time() + 3600
            return self._token
