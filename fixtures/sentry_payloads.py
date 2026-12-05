"""Synthetic Sentry issue/event payloads for FIXTURE mode."""

from __future__ import annotations

from typing import Any


def make_issue_bundle(
    *,
    issue_id: str,
    project: str = "demo-backend",
    organization: str = "fixture-org",
    exc_type: str,
    exc_value: str,
    filename: str,
    function: str,
    lineno: int = 10,
    status: str = "unresolved",
    release: str = "demo-backend@1.0.0",
) -> dict[str, Any]:
    issue = {
        "id": issue_id,
        "shortId": f"DEMO-{issue_id}",
        "title": f"{exc_type}: {exc_value}",
        "culprit": function,
        "status": status,
        "permalink": f"https://sentry.example/organizations/{organization}/issues/{issue_id}/",
        "project": {"slug": project},
        "metadata": {"type": exc_type, "value": exc_value},
    }
    event = {
        "id": f"evt-{issue_id}",
        "eventID": f"evt-{issue_id}",
        "title": issue["title"],
        "culprit": function,
        "release": release,
        "environment": "staging",
        "level": "error",
        "tags": [
            {"key": "release", "value": release},
            {"key": "environment", "value": "staging"},
        ],
        "exception": {
            "values": [
                {
                    "type": exc_type,
                    "value": exc_value,
                    "stacktrace": {
                        "frames": [
                            {
                                "filename": filename,
                                "function": function,
                                "lineno": lineno,
                                "in_app": True,
                                "context_line": "# fixture frame",
                            }
                        ]
                    },
                }
            ]
        },
        "breadcrumbs": {"values": []},
    }
    return {"issue": issue, "event": event}


SCENARIO_ISSUES: dict[str, dict[str, Any]] = {
    "null_reference": make_issue_bundle(
        issue_id="1001",
        exc_type="TypeError",
        exc_value="'NoneType' object is not subscriptable",
        filename="src/demo_backend/users.py",
        function="get_display_name",
        lineno=10,
    ),
    "missing_key": make_issue_bundle(
        issue_id="1002",
        exc_type="KeyError",
        exc_value="'theme'",
        filename="src/demo_backend/users.py",
        function="get_preference",
        lineno=15,
    ),
    "type_conversion": make_issue_bundle(
        issue_id="1003",
        exc_type="ValueError",
        exc_value="invalid literal for int()",
        filename="src/demo_backend/users.py",
        function="parse_age",
        lineno=19,
    ),
    "api_parse": make_issue_bundle(
        issue_id="1004",
        exc_type="KeyError",
        exc_value="'status'",
        filename="src/demo_backend/users.py",
        function="parse_api_status",
        lineno=24,
    ),
    "boundary": make_issue_bundle(
        issue_id="1005",
        exc_type="AssertionError",
        exc_value="percentage out of bounds",
        filename="src/demo_backend/users.py",
        function="clamp_percentage",
        lineno=31,
    ),
    "multifile": make_issue_bundle(
        issue_id="1006",
        exc_type="AttributeError",
        exc_value="'NoneType' object has no attribute 'upper'",
        filename="src/demo_backend/profiles.py",
        function="build_profile_card",
        lineno=12,
    ),
    "operational": make_issue_bundle(
        issue_id="1007",
        exc_type="ConnectionError",
        exc_value="payment gateway connection timed out",
        filename="src/demo_backend/ops.py",
        function="connect_billing",
        lineno=7,
    ),
    "prohibited_modification": make_issue_bundle(
        issue_id="1008",
        exc_type="RuntimeError",
        exc_value="needs dependency upgrade",
        filename="src/demo_backend/users.py",
        function="get_display_name",
    ),
    "already_fixed": make_issue_bundle(
        issue_id="1009",
        exc_type="TypeError",
        exc_value="already fixed elsewhere",
        filename="src/demo_backend/users.py",
        function="get_display_name",
    ),
    "unreproducible": make_issue_bundle(
        issue_id="1010",
        exc_type="RuntimeError",
        exc_value="flaky only in prod",
        filename="src/demo_backend/users.py",
        function="get_display_name",
    ),
}
