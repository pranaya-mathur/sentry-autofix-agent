"""Normalize Sentry issue/event payloads into a stable internal schema."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.security.redaction import default_redactor


class StackFrame(BaseModel):
    filename: str | None = None
    function: str | None = None
    abs_path: str | None = None
    lineno: int | None = None
    context_line: str | None = None
    in_app: bool = False
    module: str | None = None


class NormalizedIssue(BaseModel):
    issue_id: str
    organization: str | None = None
    project: str | None = None
    project_slug: str | None = None
    title: str | None = None
    culprit: str | None = None
    status: str | None = None
    permalink: str | None = None
    level: str | None = None
    environment: str | None = None
    release: str | None = None
    exception_type: str | None = None
    exception_value: str | None = None
    exception_chain: list[str] = Field(default_factory=list)
    frames: list[StackFrame] = Field(default_factory=list)
    in_app_frames: list[StackFrame] = Field(default_factory=list)
    breadcrumbs: list[dict[str, Any]] = Field(default_factory=list)
    event_id: str | None = None
    raw_redacted: dict[str, Any] = Field(default_factory=dict)


def _extract_frames(event: dict[str, Any]) -> list[StackFrame]:
    frames: list[StackFrame] = []
    # Preferred: entries type exception
    for entry in event.get("entries") or []:
        if entry.get("type") != "exception":
            continue
        for value in (entry.get("data") or {}).get("values") or []:
            stacktrace = value.get("stacktrace") or {}
            for fr in stacktrace.get("frames") or []:
                frames.append(
                    StackFrame(
                        filename=fr.get("filename"),
                        function=fr.get("function"),
                        abs_path=fr.get("abs_path"),
                        lineno=fr.get("lineNo") or fr.get("lineno"),
                        context_line=fr.get("context_line"),
                        in_app=bool(fr.get("inApp") if "inApp" in fr else fr.get("in_app")),
                        module=fr.get("module"),
                    )
                )
    if frames:
        return frames

    # Alternate: event.exception.values
    for value in (event.get("exception") or {}).get("values") or []:
        stacktrace = value.get("stacktrace") or {}
        for fr in stacktrace.get("frames") or []:
            frames.append(
                StackFrame(
                    filename=fr.get("filename"),
                    function=fr.get("function"),
                    abs_path=fr.get("abs_path"),
                    lineno=fr.get("lineno") or fr.get("lineNo"),
                    context_line=fr.get("context_line"),
                    in_app=bool(fr.get("in_app") or fr.get("inApp")),
                    module=fr.get("module"),
                )
            )
    return frames


def _extract_exception(event: dict[str, Any]) -> tuple[str | None, str | None, list[str]]:
    chain: list[str] = []
    for entry in event.get("entries") or []:
        if entry.get("type") != "exception":
            continue
        values = (entry.get("data") or {}).get("values") or []
        if not values:
            continue
        primary = values[-1]
        for v in values:
            t = v.get("type") or ""
            val = v.get("value") or ""
            chain.append(f"{t}: {val}".strip(": "))
        return primary.get("type"), primary.get("value"), chain

    values = (event.get("exception") or {}).get("values") or []
    if values:
        primary = values[-1]
        for v in values:
            chain.append(f"{v.get('type')}: {v.get('value')}".strip(": "))
        return primary.get("type"), primary.get("value"), chain
    return None, None, []


def _normalize_release(raw: Any) -> str | None:
    """Sentry may return release as a string or a nested object."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        for key in ("version", "shortVersion", "ref"):
            val = raw.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        return None
    return str(raw)


def normalize_issue_event(
    *,
    issue: dict[str, Any],
    event: dict[str, Any] | None = None,
    organization: str | None = None,
    project: str | None = None,
) -> NormalizedIssue:
    redactor = default_redactor()
    event = event or {}
    frames = _extract_frames(event)
    in_app = [f for f in frames if f.in_app]
    exc_type, exc_value, chain = _extract_exception(event)

    tags = {t.get("key"): t.get("value") for t in (event.get("tags") or []) if isinstance(t, dict)}
    release = _normalize_release(
        event.get("release") or tags.get("release") or (issue.get("metadata") or {}).get("release")
    )
    environment = event.get("environment") or tags.get("environment")

    project_slug = (
        project or (issue.get("project") or {}).get("slug")
        if isinstance(issue.get("project"), dict)
        else issue.get("project")
    )

    permalink = issue.get("permalink") or issue.get("web_url")
    issue_id = str(issue.get("id") or issue.get("shortId") or "")

    normalized = NormalizedIssue(
        issue_id=issue_id,
        organization=organization or issue.get("organization"),
        project=str(project_slug) if project_slug else None,
        project_slug=str(project_slug) if project_slug else None,
        title=issue.get("title") or event.get("title"),
        culprit=issue.get("culprit") or event.get("culprit"),
        status=issue.get("status"),
        permalink=permalink,
        level=event.get("level") or issue.get("level"),
        environment=environment,
        release=release,
        exception_type=exc_type or (issue.get("metadata") or {}).get("type"),
        exception_value=exc_value or (issue.get("metadata") or {}).get("value"),
        exception_chain=chain,
        frames=frames,
        in_app_frames=in_app,
        breadcrumbs=[
            redactor.redact_mapping(b)
            for b in ((event.get("breadcrumbs") or {}).get("values") or [])[:20]
        ],
        event_id=event.get("eventID") or event.get("id") or event.get("event_id"),
        raw_redacted=redactor.redact_mapping({"issue": issue, "event_keys": list(event.keys())}),
    )
    # Redact exception value
    if normalized.exception_value:
        normalized.exception_value = redactor.redact_text(normalized.exception_value)
    return normalized
