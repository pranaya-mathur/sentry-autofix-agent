from __future__ import annotations

import httpx
import pytest
import respx

from app.integrations.sentry.client import SentryClient, SentryClientError
from app.integrations.sentry.normalize import normalize_issue_event


@pytest.mark.integration
@respx.mock
def test_get_issue_and_latest_event():
    respx.get("https://sentry.io/api/0/issues/1/").mock(
        return_value=httpx.Response(200, json={"id": "1", "title": "boom", "status": "unresolved"})
    )
    respx.get("https://sentry.io/api/0/issues/1/events/latest/").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "e1",
                "exception": {
                    "values": [
                        {
                            "type": "TypeError",
                            "value": "x",
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "a.py",
                                        "function": "f",
                                        "lineno": 1,
                                        "in_app": True,
                                    }
                                ]
                            },
                        }
                    ]
                },
            },
        )
    )
    client = SentryClient(token="t")
    issue, event = client.fetch_issue_bundle("1")
    norm = normalize_issue_event(issue=issue, event=event, organization="o", project="p")
    assert norm.exception_type == "TypeError"
    assert norm.in_app_frames


@pytest.mark.integration
@respx.mock
def test_auth_failure():
    respx.get("https://sentry.io/api/0/issues/1/").mock(return_value=httpx.Response(401))
    client = SentryClient(token="bad")
    with pytest.raises(SentryClientError):
        client.get_issue("1")
