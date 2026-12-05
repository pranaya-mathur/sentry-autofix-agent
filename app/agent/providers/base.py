"""Provider-independent LLM interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class ModelResponse:
    output_text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_output: list[Any] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    model: str | None = None
    error: str | None = None


class LLMProvider(ABC):
    @abstractmethod
    def complete(
        self,
        *,
        instructions: str,
        input_messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str | None = None,
        timeout: float | None = None,
    ) -> ModelResponse:
        raise NotImplementedError
