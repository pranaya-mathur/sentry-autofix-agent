"""Amazon Bedrock Converse API adapter with native tool use.

Translates the engine's Responses-API-shaped history (role messages,
function_call, function_call_output) into Bedrock Converse messages
(text / toolUse / toolResult blocks) and back.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.agent.providers.base import LLMProvider, ModelResponse, ToolCall


class BedrockConverseProvider(LLMProvider):
    def __init__(
        self,
        *,
        region: str,
        default_model: str,
        max_tokens: int = 8192,
        read_timeout: float = 300.0,
    ) -> None:
        import boto3
        from botocore.config import Config

        self.client = boto3.client(
            "bedrock-runtime",
            region_name=region,
            config=Config(read_timeout=read_timeout, retries={"max_attempts": 4, "mode": "adaptive"}),
        )
        self.default_model = default_model
        self.max_tokens = min(max_tokens, 8192)

    # ---- format conversion -------------------------------------------------
    @staticmethod
    def _tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for t in tools or []:
            fn = t.get("function", t)
            out.append(
                {
                    "toolSpec": {
                        "name": fn["name"],
                        "description": (fn.get("description") or fn["name"])[:4000],
                        "inputSchema": {"json": fn.get("parameters") or {"type": "object", "properties": {}}},
                    }
                }
            )
        return out

    @staticmethod
    def _messages(items: list[Any]) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = []

        def push(role: str, block: dict[str, Any]) -> None:
            if msgs and msgs[-1]["role"] == role:
                msgs[-1]["content"].append(block)
            else:
                msgs.append({"role": role, "content": [block]})

        for it in items:
            if not isinstance(it, dict):
                if getattr(it, "type", None) == "function_call":
                    it = {"type": "function_call", "call_id": it.call_id, "name": it.name, "arguments": it.arguments}
                else:
                    continue
            kind = it.get("type")
            if kind == "function_call":
                try:
                    args = json.loads(it.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {"_raw": it.get("arguments")}
                if not isinstance(args, dict):
                    args = {"value": args}
                push("assistant", {"toolUse": {"toolUseId": it["call_id"], "name": it["name"], "input": args}})
            elif kind == "function_call_output":
                push("user", {"toolResult": {"toolUseId": it["call_id"], "content": [{"text": str(it.get("output") or "")}]}})
            elif it.get("role") in ("user", "assistant"):
                content = it.get("content")
                if isinstance(content, list):
                    text = "\n".join(
                        c.get("text", "") for c in content if isinstance(c, dict) and c.get("text")
                    )
                else:
                    text = str(content or "")
                if text.strip():
                    push(it["role"], {"text": text})

        if msgs and msgs[0]["role"] != "user":
            msgs.insert(0, {"role": "user", "content": [{"text": "Continue."}]})
        return msgs

    # ---- call --------------------------------------------------------------
    def complete(
        self,
        *,
        instructions: str,
        input_messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str | None = None,
        timeout: float | None = None,
    ) -> ModelResponse:
        model_id = model or self.default_model
        kwargs: dict[str, Any] = {
            "modelId": model_id,
            "system": [{"text": instructions}],
            "messages": self._messages(input_messages),
            "inferenceConfig": {"maxTokens": self.max_tokens},
        }
        tool_specs = self._tools(tools)
        if tool_specs:
            kwargs["toolConfig"] = {"tools": tool_specs}
        try:
            resp = self.client.converse(**kwargs)
        except Exception as exc:  # noqa: BLE001 — normalize provider errors
            return ModelResponse(output_text=None, error=str(exc), model=model_id)

        blocks = ((resp.get("output") or {}).get("message") or {}).get("content") or []
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        raw: list[Any] = []
        for b in blocks:
            if "text" in b and b["text"]:
                text_parts.append(b["text"])
            elif "toolUse" in b:
                tu = b["toolUse"]
                call_id = tu.get("toolUseId") or f"call_{uuid.uuid4().hex[:12]}"
                args = json.dumps(tu.get("input") or {})
                tool_calls.append(ToolCall(id=call_id, name=tu["name"], arguments=args))
                raw.append({"type": "function_call", "call_id": call_id, "name": tu["name"], "arguments": args})
        usage = resp.get("usage") or {}
        return ModelResponse(
            output_text="\n".join(text_parts) if text_parts else None,
            tool_calls=tool_calls,
            raw_output=raw,
            input_tokens=int(usage.get("inputTokens") or 0),
            output_tokens=int(usage.get("outputTokens") or 0),
            model=model_id,
        )
