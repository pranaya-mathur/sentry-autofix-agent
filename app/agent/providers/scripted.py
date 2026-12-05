"""Deterministic scripted LLM provider for FIXTURE / tests.

Never used as production default. Scenario scripts drive tool-call sequences.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.providers.base import LLMProvider, ModelResponse, ToolCall


@dataclass
class ScriptStep:
    tool_calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    output_text: str | None = None


class ScriptedProvider(LLMProvider):
    def __init__(self, steps: list[ScriptStep] | None = None) -> None:
        self.steps = list(steps or [])
        self.index = 0

    def complete(
        self,
        *,
        instructions: str,
        input_messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str | None = None,
        timeout: float | None = None,
    ) -> ModelResponse:
        if self.index >= len(self.steps):
            return ModelResponse(output_text="done", tool_calls=[])
        step = self.steps[self.index]
        self.index += 1
        calls = []
        raw = []
        for i, (name, args) in enumerate(step.tool_calls):
            import json

            call_id = f"call_{self.index}_{i}"
            calls.append(ToolCall(id=call_id, name=name, arguments=json.dumps(args)))
            raw.append({"type": "function_call", "call_id": call_id, "name": name})
        return ModelResponse(
            output_text=step.output_text,
            tool_calls=calls,
            raw_output=raw,
            input_tokens=10,
            output_tokens=10,
            model=model or "scripted",
        )
