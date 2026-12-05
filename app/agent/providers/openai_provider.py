"""OpenAI Responses API adapter with native function calling."""

from __future__ import annotations

from typing import Any

from openai import OpenAI

from app.agent.providers.base import LLMProvider, ModelResponse, ToolCall


class OpenAIProvider(LLMProvider):
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        default_model: str = "gpt-4.1",
    ) -> None:
        kwargs: dict[str, Any] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self.client = OpenAI(**kwargs)
        self.default_model = default_model

    def complete(
        self,
        *,
        instructions: str,
        input_messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str | None = None,
        timeout: float | None = None,
    ) -> ModelResponse:
        try:
            response = self.client.responses.create(
                model=model or self.default_model,
                instructions=instructions,
                input=input_messages,
                tools=tools or None,
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001 — normalize provider errors
            return ModelResponse(output_text=None, error=str(exc))

        tool_calls: list[ToolCall] = []
        raw_output = []
        text_parts: list[str] = []
        for item in response.output or []:
            raw_output.append(item)
            item_type = getattr(item, "type", None)
            if item_type == "function_call":
                tool_calls.append(
                    ToolCall(
                        id=getattr(item, "call_id", None) or getattr(item, "id", ""),
                        name=item.name,
                        arguments=item.arguments or "{}",
                    )
                )
            elif item_type == "message":
                for content in getattr(item, "content", []) or []:
                    if getattr(content, "type", None) == "output_text":
                        text_parts.append(content.text)

        usage = getattr(response, "usage", None)
        return ModelResponse(
            output_text="\n".join(text_parts)
            if text_parts
            else getattr(response, "output_text", None),
            tool_calls=tool_calls,
            raw_output=raw_output,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            model=model or self.default_model,
        )
