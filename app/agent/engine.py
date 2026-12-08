"""Bounded custom tool-calling agent engine.

Application code owns the workflow state machine; the model only selects tools.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from app.agent.context import AgentContext
from app.agent.prompts import SYSTEM_INSTRUCTIONS, build_user_prompt
from app.agent.providers.base import LLMProvider, ModelResponse
from app.agent.schemas import RootCauseReport
from app.logging_setup import get_logger
from app.tools.registry import PATCH_TOOLS, ToolContext, ToolRegistry

log = get_logger(__name__)


@dataclass
class AgentResult:
    completed: bool
    escalated: bool
    escalation_reason: str | None = None
    root_cause: dict[str, Any] | None = None
    reproduction_plan: dict[str, Any] | None = None
    candidate_patch: str | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    model_requests: int = 0
    tool_calls: int = 0
    token_usage: int = 0
    stop_reason: str = ""
    root_cause_report: RootCauseReport | None = None


class AgentEngine:
    def __init__(
        self,
        *,
        provider: LLMProvider,
        registry: ToolRegistry,
        max_model_requests: int = 20,
        max_tool_calls: int = 40,
        max_duration_seconds: int = 600,
        token_budget: int = 200_000,
        model: str | None = None,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.max_model_requests = max_model_requests
        self.max_tool_calls = max_tool_calls
        self.max_duration_seconds = max_duration_seconds
        self.token_budget = token_budget
        self.model = model

    def run(
        self,
        *,
        tool_ctx: ToolContext,
        issue_summary: dict[str, Any],
        meta: dict[str, Any],
        cancel_check: Any | None = None,
    ) -> AgentResult:
        ctx = AgentContext(token_budget=self.token_budget)
        ctx.add({"role": "user", "content": build_user_prompt(issue_summary)})

        started = time.monotonic()
        model_requests = 0
        tool_calls = 0
        token_usage = 0
        nudges = 0
        max_nudges = 2
        input_list: list[dict[str, Any]] = list(ctx.messages)

        while True:
            if cancel_check and cancel_check():
                return self._result(
                    tool_ctx,
                    completed=False,
                    stop_reason="cancelled",
                    model_requests=model_requests,
                    tool_calls=tool_calls,
                    token_usage=token_usage,
                    meta=meta,
                )
            if time.monotonic() - started > self.max_duration_seconds:
                return self._result(
                    tool_ctx,
                    completed=False,
                    stop_reason="investigation_timeout",
                    model_requests=model_requests,
                    tool_calls=tool_calls,
                    token_usage=token_usage,
                    meta=meta,
                )
            if model_requests >= self.max_model_requests:
                return self._result(
                    tool_ctx,
                    completed=bool(tool_ctx.candidate_patch and tool_ctx.root_cause),
                    stop_reason="model_request_budget",
                    model_requests=model_requests,
                    tool_calls=tool_calls,
                    token_usage=token_usage,
                    meta=meta,
                )
            if tool_calls >= self.max_tool_calls:
                return self._result(
                    tool_ctx,
                    completed=bool(tool_ctx.candidate_patch and tool_ctx.root_cause),
                    stop_reason="tool_call_budget",
                    model_requests=model_requests,
                    tool_calls=tool_calls,
                    token_usage=token_usage,
                    meta=meta,
                )

            tools = self.registry.openai_tools(tool_ctx.allowed_tools)
            response: ModelResponse = self.provider.complete(
                instructions=SYSTEM_INSTRUCTIONS,
                input_messages=input_list,
                tools=tools,
                model=self.model,
            )
            model_requests += 1
            token_usage += response.input_tokens + response.output_tokens

            if response.error:
                return self._result(
                    tool_ctx,
                    completed=False,
                    stop_reason=f"provider_error:{response.error}",
                    model_requests=model_requests,
                    tool_calls=tool_calls,
                    token_usage=token_usage,
                    meta=meta,
                )

            if not response.tool_calls:
                # Model replied with prose only. Nudge toward required outcome tools
                # before terminating, while budget remains.
                if (
                    not tool_ctx.candidate_patch
                    and not tool_ctx.escalated
                    and nudges < max_nudges
                    and model_requests < self.max_model_requests
                ):
                    nudges += 1
                    if response.output_text:
                        input_list.append(
                            {"role": "assistant", "content": response.output_text}
                        )
                    input_list.append(
                        {
                            "role": "user",
                            "content": (
                                "Do not answer in prose only. Call tools to finish: "
                                "submit_root_cause (with evidence IDs), "
                                "submit_reproduction_plan, then submit_candidate_patch "
                                "as a unified diff — or escalate_to_human if blocked."
                            ),
                        }
                    )
                    continue
                stop = "completed" if tool_ctx.candidate_patch else "no_tool_calls"
                return self._result(
                    tool_ctx,
                    completed=bool(tool_ctx.candidate_patch and tool_ctx.root_cause)
                    and not tool_ctx.escalated,
                    stop_reason=stop,
                    model_requests=model_requests,
                    tool_calls=tool_calls,
                    token_usage=token_usage,
                    meta=meta,
                )

            # Append model output then tool results (Responses API shape)
            if response.raw_output:
                for item in response.raw_output:
                    if isinstance(item, dict):
                        input_list.append(item)
                    else:
                        # SDK object — serialize function_call fields
                        if getattr(item, "type", None) == "function_call":
                            input_list.append(
                                {
                                    "type": "function_call",
                                    "call_id": getattr(item, "call_id", ""),
                                    "name": item.name,
                                    "arguments": item.arguments,
                                }
                            )

            for call in response.tool_calls:
                tool_calls += 1
                result = self.registry.dispatch(tool_ctx, call.name, call.arguments)
                input_list.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.id,
                        "output": json.dumps(result),
                    }
                )
                log.info(
                    "tool_call",
                    tool=call.name,
                    ok=result.get("ok", True),
                    repair_meta=meta.get("repair_id"),
                )
                if tool_ctx.escalated:
                    return self._result(
                        tool_ctx,
                        completed=False,
                        stop_reason="escalated",
                        model_requests=model_requests,
                        tool_calls=tool_calls,
                        token_usage=token_usage,
                        meta=meta,
                    )
                if (
                    tool_ctx.candidate_patch
                    and tool_ctx.root_cause
                    and call.name == "submit_candidate_patch"
                ):
                    return self._result(
                        tool_ctx,
                        completed=True,
                        stop_reason="patch_submitted",
                        model_requests=model_requests,
                        tool_calls=tool_calls,
                        token_usage=token_usage,
                        meta=meta,
                    )

                if tool_calls >= self.max_tool_calls:
                    break

    def _result(
        self,
        tool_ctx: ToolContext,
        *,
        completed: bool,
        stop_reason: str,
        model_requests: int,
        tool_calls: int,
        token_usage: int,
        meta: dict[str, Any],
    ) -> AgentResult:
        report = None
        if tool_ctx.root_cause:
            try:
                report = RootCauseReport(
                    sentry_issue_id=str(meta.get("sentry_issue_id", "")),
                    repository_id=str(meta.get("repository_id", "")),
                    affected_release=meta.get("release"),
                    investigated_commit_sha=tool_ctx.session.base_commit,
                    pr_base_commit_sha=tool_ctx.session.base_commit,
                    exception_type=meta.get("exception_type"),
                    exception_explanation=tool_ctx.root_cause.get("exception_explanation", ""),
                    root_cause=tool_ctx.root_cause.get("root_cause", ""),
                    affected_source_files=tool_ctx.root_cause.get("affected_files")
                    or tool_ctx.root_cause.get("affected_source_files")
                    or [],
                    affected_functions=tool_ctx.root_cause.get("affected_functions") or [],
                    supporting_evidence_ids=tool_ctx.root_cause.get("supporting_evidence_ids")
                    or [],
                    assumptions=tool_ctx.root_cause.get("assumptions") or [],
                    reproduction_strategy=(tool_ctx.reproduction_plan or {}).get("strategy"),
                    proposed_minimal_repair=tool_ctx.root_cause.get("proposed_minimal_repair", ""),
                    expected_side_effects=tool_ctx.root_cause.get("expected_side_effects"),
                    remaining_uncertainty=tool_ctx.root_cause.get("remaining_uncertainty"),
                    human_escalation_required=bool(
                        tool_ctx.root_cause.get("human_escalation_required")
                    ),
                )
            except Exception:  # noqa: BLE001
                report = None

        return AgentResult(
            completed=completed and not tool_ctx.escalated,
            escalated=tool_ctx.escalated,
            escalation_reason=tool_ctx.escalation_reason,
            root_cause=tool_ctx.root_cause,
            reproduction_plan=tool_ctx.reproduction_plan,
            candidate_patch=tool_ctx.candidate_patch,
            evidence=[e.__dict__ for e in tool_ctx.evidence],
            model_requests=model_requests,
            tool_calls=tool_calls,
            token_usage=token_usage,
            stop_reason=stop_reason,
            root_cause_report=report,
        )


def default_allowed_tools() -> set[str]:
    return set(PATCH_TOOLS)
