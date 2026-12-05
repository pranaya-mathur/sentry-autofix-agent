"""Agent conversation context with compaction."""

from __future__ import annotations

from typing import Any


class AgentContext:
    def __init__(self, *, token_budget: int = 200_000) -> None:
        self.token_budget = token_budget
        self.messages: list[dict[str, Any]] = []
        self.approx_tokens = 0

    def add(self, item: dict[str, Any] | list[dict[str, Any]]) -> None:
        if isinstance(item, list):
            for i in item:
                self.add(i)
            return
        self.messages.append(item)
        self.approx_tokens += max(1, len(str(item)) // 4)
        self.compact_if_needed()

    def compact_if_needed(self) -> None:
        if self.approx_tokens <= self.token_budget:
            return
        # Keep system/first user + recent tail
        if len(self.messages) <= 4:
            return
        head = self.messages[:2]
        tail = self.messages[-6:]
        self.messages = (
            head
            + [
                {
                    "role": "user",
                    "content": "[context compacted: intermediate tool transcripts omitted]",
                }
            ]
            + tail
        )
        self.approx_tokens = sum(max(1, len(str(m)) // 4) for m in self.messages)
