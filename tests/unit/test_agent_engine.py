from __future__ import annotations

from pathlib import Path

from app.agent.engine import AgentEngine
from app.agent.providers.scripted import ScriptedProvider, ScriptStep
from app.config.settings import get_settings
from app.sandbox.manager import SandboxManager
from app.tools.registry import ToolContext, build_default_registry


def test_unknown_tool_and_budget(tmp_path: Path):
    settings = get_settings()
    settings.workspace_root = tmp_path / "ws"
    settings.workspace_root.mkdir()
    sm = SandboxManager(settings)
    session = sm.create_from_local(
        repo_id="demo-backend", source_path=Path("fixtures/demo-backend")
    )
    provider = ScriptedProvider(
        [
            ScriptStep(tool_calls=[("escalate_to_human", {"reason": "stop"})]),
        ]
    )
    ctx = ToolContext(
        session=session,
        repository_id="demo-backend",
        allowed_tools={"escalate_to_human"},
    )
    engine = AgentEngine(
        provider=provider,
        registry=build_default_registry(),
        max_model_requests=5,
        max_tool_calls=5,
    )
    result = engine.run(
        tool_ctx=ctx,
        issue_summary={"issue_id": "1"},
        meta={"sentry_issue_id": "1", "repository_id": "demo-backend"},
    )
    assert result.escalated
    assert result.stop_reason == "escalated"
    sm.cleanup(session)


def test_unauthorized_tool(tmp_path: Path):
    settings = get_settings()
    settings.workspace_root = tmp_path / "ws"
    sm = SandboxManager(settings)
    session = sm.create_from_local(
        repo_id="demo-backend", source_path=Path("fixtures/demo-backend")
    )
    provider = ScriptedProvider(
        [
            ScriptStep(
                tool_calls=[
                    (
                        "read_file",
                        {"path": "src/demo_backend/users.py", "start_line": 1, "end_line": 5},
                    )
                ]
            )
        ]
    )
    ctx = ToolContext(session=session, repository_id="demo-backend", allowed_tools=set())
    engine = AgentEngine(provider=provider, registry=build_default_registry())
    result = engine.run(
        tool_ctx=ctx,
        issue_summary={},
        meta={"sentry_issue_id": "1", "repository_id": "demo-backend"},
    )
    # tool rejected; then provider exhausted -> no_tool_calls / completed false
    assert not result.completed
    sm.cleanup(session)
