"""Sensitive-data redaction before LLM / logging."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

DEFAULT_PATTERNS: list[tuple[str, str]] = [
    (r"(?i)(api[_-]?key|apikey)\s*[:=]\s*['\"]?([^\s'\"]+)", r"\1=[REDACTED]"),
    (r"(?i)(password|passwd|pwd)\s*[:=]\s*['\"]?([^\s'\"]+)", r"\1=[REDACTED]"),
    (r"(?i)(secret|token|authorization)\s*[:=]\s*['\"]?([^\s'\"]+)", r"\1=[REDACTED]"),
    (r"(?i)bearer\s+[a-z0-9\-._~+/]+=*", "Bearer [REDACTED]"),
    (r"(?i)(sk-[a-zA-Z0-9]{10,})", "[REDACTED_API_KEY]"),
    (r"(?i)(ghp_[a-zA-Z0-9]{20,})", "[REDACTED_GITHUB_TOKEN]"),
    (r"(?i)(xox[baprs]-[a-zA-Z0-9-]{10,})", "[REDACTED_SLACK_TOKEN]"),
    (
        r"(?i)(postgres(?:ql)?|mysql|mongodb|redis)://[^\s]+",
        "[REDACTED_CONNECTION_STRING]",
    ),
    (
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?"
        r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        "[REDACTED_PRIVATE_KEY]",
    ),
    (r"(?i)cookie:\s*[^\n]+", "Cookie: [REDACTED]"),
    (r"(?i)set-cookie:\s*[^\n]+", "Set-Cookie: [REDACTED]"),
    (
        r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        "[REDACTED_EMAIL]",
    ),
]


@dataclass
class Redactor:
    patterns: list[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_PATTERNS))
    max_chars: int = 50_000
    compiled: list[tuple[re.Pattern[str], str]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.compiled = [(re.compile(p), repl) for p, repl in self.patterns]

    def redact_text(self, text: str | None) -> str:
        if not text:
            return ""
        out = text
        for pattern, repl in self.compiled:
            out = pattern.sub(repl, out)
        if len(out) > self.max_chars:
            out = out[: self.max_chars] + "\n...[TRUNCATED]"
        return out

    def redact_mapping(self, data: Any, depth: int = 0) -> Any:
        if depth > 12:
            return "[MAX_DEPTH]"
        if isinstance(data, dict):
            result: dict[str, Any] = {}
            for k, v in data.items():
                key_l = str(k).lower()
                if any(
                    s in key_l
                    for s in (
                        "password",
                        "secret",
                        "token",
                        "authorization",
                        "cookie",
                        "api_key",
                        "apikey",
                        "private_key",
                    )
                ):
                    result[str(k)] = "[REDACTED]"
                else:
                    result[str(k)] = self.redact_mapping(v, depth + 1)
            return result
        if isinstance(data, list):
            return [self.redact_mapping(i, depth + 1) for i in data[:200]]
        if isinstance(data, str):
            return self.redact_text(data)
        return data


_default: Redactor | None = None


def default_redactor() -> Redactor:
    global _default
    if _default is None:
        _default = Redactor()
    return _default
