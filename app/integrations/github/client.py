"""GitHub REST API client for trusted publishing.

Permissions expected (GitHub App):
- Metadata: read
- Contents: read/write
- Pull requests: read/write
No administration, secrets, workflows, or deployments.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.integrations.github.auth import GitHubAppAuth


class GitHubClientError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GitHubClient:
    def __init__(
        self,
        *,
        token: str | None = None,
        auth: GitHubAppAuth | None = None,
        api_base_url: str = "https://api.github.com",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.auth = auth
        self._static_token = token
        self.api_base_url = api_base_url.rstrip("/")
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        if self.auth:
            token = self.auth.get_installation_token()
        elif self._static_token:
            token = self._static_token
        else:
            raise GitHubClientError("No GitHub authentication configured")
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.api_base_url,
            headers=self._headers(),
            transport=self._transport,
            timeout=60.0,
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        with self._client() as client:
            resp = client.request(method, path, **kwargs)
            if resp.status_code == 404:
                raise GitHubClientError("Not found", status_code=404)
            if resp.status_code >= 400:
                raise GitHubClientError(
                    f"GitHub API error {resp.status_code}: {resp.text[:500]}",
                    status_code=resp.status_code,
                )
            if resp.status_code == 204 or not resp.content:
                return None
            return resp.json()

    def get_ref(self, owner: str, repo: str, ref: str) -> dict[str, Any]:
        return self._request("GET", f"/repos/{owner}/{repo}/git/ref/heads/{ref}")

    def get_commit_sha(self, owner: str, repo: str, branch: str) -> str:
        data = self.get_ref(owner, repo, branch)
        return data["object"]["sha"]

    def get_branch_protection(self, owner: str, repo: str, branch: str) -> dict[str, Any] | None:
        try:
            return self._request("GET", f"/repos/{owner}/{repo}/branches/{branch}/protection")
        except GitHubClientError as exc:
            if exc.status_code == 404:
                return None
            if exc.status_code == 403:
                # Free private repos cannot use classic branch protection
                return None
            raise

    def verify_human_review_protection(
        self, owner: str, repo: str, branch: str
    ) -> tuple[bool, str]:
        protection = self.get_branch_protection(owner, repo, branch)
        if not protection:
            return False, "Branch protection not configured"
        pr_reviews = protection.get("required_pull_request_reviews") or {}
        if not pr_reviews:
            return False, "Required pull request reviews not enabled"
        # enforce_admins is informational; we require reviews only
        _ = protection.get("enforce_admins") or {}
        allow_force = protection.get("allow_force_pushes")
        if isinstance(allow_force, dict) and allow_force.get("enabled"):
            return False, "Force pushes are allowed on protected branch"
        return True, "Required reviews configured"

    def create_ref(self, owner: str, repo: str, branch: str, sha: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/repos/{owner}/{repo}/git/refs",
            json={"ref": f"refs/heads/{branch}", "sha": sha},
        )

    def get_ref_if_exists(self, owner: str, repo: str, branch: str) -> dict[str, Any] | None:
        try:
            return self.get_ref(owner, repo, branch)
        except GitHubClientError as exc:
            if exc.status_code == 404:
                return None
            raise

    def create_blob(self, owner: str, repo: str, content: str, encoding: str = "utf-8") -> str:
        data = self._request(
            "POST",
            f"/repos/{owner}/{repo}/git/blobs",
            json={"content": content, "encoding": encoding},
        )
        return data["sha"]

    def create_commit_via_contents_api(
        self,
        owner: str,
        repo: str,
        *,
        branch: str,
        path: str,
        content_b64: str,
        message: str,
        sha: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "message": message,
            "content": content_b64,
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha
        return self._request("PUT", f"/repos/{owner}/{repo}/contents/{path}", json=payload)

    def create_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        title: str,
        head: str,
        base: str,
        body: str,
        draft: bool = False,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/repos/{owner}/{repo}/pulls",
            json={
                "title": title,
                "head": head,
                "base": base,
                "body": body,
                "draft": draft,
            },
        )

    def find_pull_request(
        self, owner: str, repo: str, head: str, base: str
    ) -> dict[str, Any] | None:
        data = self._request(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            params={"head": f"{owner}:{head}", "base": base, "state": "open"},
        )
        if isinstance(data, list) and data:
            return data[0]
        return None

    def get_pull_request(self, owner: str, repo: str, number: int) -> dict[str, Any]:
        return self._request("GET", f"/repos/{owner}/{repo}/pulls/{number}")

    def request_reviewers(
        self, owner: str, repo: str, pr_number: int, reviewers: list[str]
    ) -> dict[str, Any] | None:
        if not reviewers:
            return None
        return self._request(
            "POST",
            f"/repos/{owner}/{repo}/pulls/{pr_number}/requested_reviewers",
            json={"reviewers": reviewers},
        )

    def compare(self, owner: str, repo: str, base: str, head: str) -> dict[str, Any]:
        return self._request("GET", f"/repos/{owner}/{repo}/compare/{base}...{head}")


class FixtureGitHubClient:
    """Simulated GitHub client for FIXTURE mode — no network."""

    def __init__(self) -> None:
        self.refs: dict[str, str] = {}
        self.pulls: list[dict[str, Any]] = []
        self.protections: dict[str, dict[str, Any]] = {}

    def get_commit_sha(self, owner: str, repo: str, branch: str) -> str:
        return self.refs.get(f"{owner}/{repo}:{branch}", "a" * 40)

    def verify_human_review_protection(
        self, owner: str, repo: str, branch: str
    ) -> tuple[bool, str]:
        key = f"{owner}/{repo}:{branch}"
        if key in self.protections:
            return True, "fixture protection ok"
        return True, "fixture mode assumes protection"

    def create_ref(self, owner: str, repo: str, branch: str, sha: str) -> dict[str, Any]:
        self.refs[f"{owner}/{repo}:{branch}"] = sha
        return {"ref": f"refs/heads/{branch}", "object": {"sha": sha}}

    def get_ref_if_exists(self, owner: str, repo: str, branch: str) -> dict[str, Any] | None:
        key = f"{owner}/{repo}:{branch}"
        if key not in self.refs:
            return None
        return {"ref": f"refs/heads/{branch}", "object": {"sha": self.refs[key]}}

    def create_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        title: str,
        head: str,
        base: str,
        body: str,
        draft: bool = False,
    ) -> dict[str, Any]:
        existing = self.find_pull_request(owner, repo, head, base)
        if existing:
            return existing
        pr = {
            "number": len(self.pulls) + 1,
            "html_url": f"https://github.com/{owner}/{repo}/pull/{len(self.pulls) + 1}",
            "title": title,
            "head": {"ref": head},
            "base": {"ref": base},
            "body": body,
            "draft": draft,
            "simulated": True,
        }
        self.pulls.append(pr)
        return pr

    def find_pull_request(
        self, owner: str, repo: str, head: str, base: str
    ) -> dict[str, Any] | None:
        for pr in self.pulls:
            if pr["head"]["ref"] == head and pr["base"]["ref"] == base:
                return pr
        return None

    def get_pull_request(self, owner: str, repo: str, number: int) -> dict[str, Any]:
        for pr in self.pulls:
            if pr["number"] == number:
                return {**pr, "state": "open"}
        raise GitHubClientError("Not found", status_code=404)

    def request_reviewers(
        self, owner: str, repo: str, pr_number: int, reviewers: list[str]
    ) -> dict[str, Any]:
        return {"reviewers": reviewers}
