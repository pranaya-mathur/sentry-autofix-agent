"""Typed, permission-aware tool registry and dispatch."""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from app.logging_setup import get_logger
from app.sandbox.manager import SandboxSession
from app.security.paths import PathEscapeError, normalize_relpath, resolve_safe_path
from app.security.redaction import default_redactor

log = get_logger(__name__)


class ToolError(Exception):
    pass


@dataclass
class EvidenceItem:
    evidence_id: str
    repository_id: str
    commit_sha: str
    file_path: str | None
    line_start: int | None
    line_end: int | None
    excerpt: str
    tool_origin: str
    evidence_type: str


@dataclass
class ToolContext:
    session: SandboxSession
    repository_id: str
    allowed_tools: set[str]
    evidence: list[EvidenceItem] = field(default_factory=list)
    root_cause: dict[str, Any] | None = None
    reproduction_plan: dict[str, Any] | None = None
    candidate_patch: str | None = None
    escalated: bool = False
    escalation_reason: str | None = None
    max_output_chars: int = 20_000
    sandbox_manager: Any | None = None
    require_docker_for_tests: bool = False
    expected_exception: str | None = None
    repro_precheck_attempts: int = 0

    def add_evidence(
        self,
        *,
        file_path: str | None,
        excerpt: str,
        tool_origin: str,
        evidence_type: str,
        line_start: int | None = None,
        line_end: int | None = None,
    ) -> str:
        eid = f"ev_{uuid.uuid4().hex[:10]}"
        self.evidence.append(
            EvidenceItem(
                evidence_id=eid,
                repository_id=self.repository_id,
                commit_sha=self.session.base_commit,
                file_path=file_path,
                line_start=line_start,
                line_end=line_end,
                excerpt=excerpt[:5000],
                tool_origin=tool_origin,
                evidence_type=evidence_type,
            )
        )
        return eid


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


Handler = Callable[[ToolContext, dict[str, Any]], dict[str, Any]]


class ToolRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec, handler: Handler) -> None:
        self._handlers[spec.name] = handler
        self._specs[spec.name] = spec

    def openai_tools(self, allowed: set[str] | None = None) -> list[dict[str, Any]]:
        tools = []
        for name, spec in self._specs.items():
            if allowed is not None and name not in allowed:
                continue
            tools.append(
                {
                    "type": "function",
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                    "strict": True,
                }
            )
        return tools

    def dispatch(
        self, ctx: ToolContext, name: str, arguments: dict[str, Any] | str
    ) -> dict[str, Any]:
        if name not in ctx.allowed_tools:
            return {"ok": False, "error": f"Tool not authorized in current state: {name}"}
        if name not in self._handlers:
            return {"ok": False, "error": f"Unknown tool: {name}"}
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                return {"ok": False, "error": "Invalid JSON arguments"}
        try:
            result = self._handlers[name](ctx, arguments)
        except (ToolError, PathEscapeError, ValidationError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        redacted = default_redactor().redact_mapping(result)
        # Bound output size
        blob = json.dumps(redacted)
        if len(blob) > ctx.max_output_chars:
            return {"ok": True, "truncated": True, "data": blob[: ctx.max_output_chars]}
        return {"ok": True, "data": redacted}


def _schema(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


def build_default_registry() -> ToolRegistry:
    reg = ToolRegistry()

    def list_files(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        rel = args.get("path") or "."
        workspace = ctx.session.workspace.resolve()
        root = resolve_safe_path(workspace, rel)
        if not root.exists():
            raise ToolError("Path not found")
        entries = []
        for p in sorted(root.rglob("*")):
            if ".git" in p.parts or p.name.startswith(".env"):
                continue
            if p.is_file():
                rel_path = str(p.relative_to(workspace)).replace("\\", "/")
                entries.append(rel_path)
            if len(entries) >= int(args.get("limit", 200)):
                break
        return {"files": entries}

    def search_code(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        pattern = args["pattern"]
        path = args.get("path") or "."
        if not path.strip():
            path = "."
        resolve_safe_path(ctx.session.workspace.resolve(), path)
        cmd = ["rg", "-n", "--no-heading", "-m", "50", pattern, path]
        proc = subprocess.run(
            cmd,
            cwd=ctx.session.workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        lines = proc.stdout.splitlines()[:50]
        eid = ctx.add_evidence(
            file_path=path,
            excerpt="\n".join(lines)[:3000],
            tool_origin="search_code",
            evidence_type="search",
        )
        return {"matches": lines, "evidence_id": eid, "exit_code": proc.returncode}

    def read_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        path = normalize_relpath(args["path"])
        start = int(args.get("start_line", 1))
        end = int(args.get("end_line", start + 200))
        if end - start > 400:
            end = start + 400
        fp = resolve_safe_path(ctx.session.workspace, path)
        if not fp.is_file():
            raise ToolError("Not a file")
        text = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, start)
        end = min(len(text), end)
        excerpt_lines = text[start - 1 : end]
        excerpt = "\n".join(f"{i + start}: {line}" for i, line in enumerate(excerpt_lines))
        eid = ctx.add_evidence(
            file_path=path,
            excerpt=excerpt,
            tool_origin="read_file",
            evidence_type="source",
            line_start=start,
            line_end=end,
        )
        return {"path": path, "content": excerpt, "evidence_id": eid}

    def inspect_symbol(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        path = normalize_relpath(args["path"])
        symbol = args["symbol"]
        fp = resolve_safe_path(ctx.session.workspace, path)
        source = fp.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            raise ToolError(f"AST parse failed: {exc}") from exc
        found = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name == symbol:
                    segment = ast.get_source_segment(source, node) or ""
                    found.append(
                        {
                            "name": node.name,
                            "lineno": node.lineno,
                            "end_lineno": getattr(node, "end_lineno", None),
                            "source": segment[:5000],
                        }
                    )
        eid = None
        if found:
            eid = ctx.add_evidence(
                file_path=path,
                excerpt=found[0]["source"],
                tool_origin="inspect_symbol",
                evidence_type="symbol",
                line_start=found[0]["lineno"],
                line_end=found[0].get("end_lineno"),
            )
        return {"matches": found, "evidence_id": eid}

    def find_references(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        symbol = args["symbol"]
        proc = subprocess.run(
            ["rg", "-n", "--no-heading", "-m", "40", rf"\b{symbol}\b", "."],
            cwd=ctx.session.workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        matches = proc.stdout.splitlines()[:40]
        eid = ctx.add_evidence(
            file_path=None,
            excerpt="\n".join(matches),
            tool_origin="find_references",
            evidence_type="references",
        )
        return {"matches": matches, "evidence_id": eid}

    def inspect_git_history(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        path = args.get("path")
        n = int(args.get("limit", 10))
        cmd = ["git", "log", f"-n{n}", "--oneline"]
        if path:
            normalize_relpath(path)
            cmd += ["--", path]
        proc = subprocess.run(
            cmd, cwd=ctx.session.workspace, capture_output=True, text=True, timeout=30, check=False
        )
        return {"log": proc.stdout.splitlines()}

    def inspect_git_diff(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        base = args.get("base", "HEAD~1")
        proc = subprocess.run(
            ["git", "diff", base, "HEAD"],
            cwd=ctx.session.workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return {"diff": proc.stdout[:20_000]}

    def inspect_existing_tests(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        ws = ctx.session.workspace
        skip = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages"}
        tests: list[str] = []
        for p in sorted(ws.rglob("test_*.py")):
            rel_parts = p.relative_to(ws).parts
            if any(part in skip for part in rel_parts):
                continue
            tests.append("/".join(rel_parts))
            if len(tests) >= 100:
                break
        return {"tests": tests}

    def inspect_repository_structure(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        structure = []
        for p in sorted(ctx.session.workspace.iterdir()):
            if p.name == ".git":
                continue
            structure.append(p.name + ("/" if p.is_dir() else ""))
        return {"entries": structure}

    def submit_root_cause(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        evidence_ids = args.get("supporting_evidence_ids") or []
        known = {e.evidence_id for e in ctx.evidence}
        if not evidence_ids or not set(evidence_ids).issubset(known):
            raise ToolError("Root cause must reference collected evidence IDs")
        ctx.root_cause = args
        return {"accepted": True}

    def submit_reproduction_plan(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        ctx.reproduction_plan = args
        return {"accepted": True}

    def _exists_at_base(ctx: ToolContext, rel: str) -> bool:
        proc = subprocess.run(["git", "cat-file", "-e", f"HEAD:{rel}"], cwd=ctx.session.workspace,
                              capture_output=True, check=False)
        return proc.returncode == 0

    def submit_candidate_patch(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        patch = args.get("unified_diff") or ""
        if not patch.strip():
            raise ToolError("Empty patch")
        from app.validation.patch_normalize import normalize_candidate_patch

        from app.validation.patch_normalize import git_apply_check

        normalized = normalize_candidate_patch(ctx.session.workspace, patch)
        if not git_apply_check(ctx.session.workspace, normalized):
            raise ToolError(
                "Patch does not apply cleanly with `git apply`. Resubmit a valid unified diff: "
                "each file needs `diff --git`, `--- a/<path>` (or `--- /dev/null` for new files), "
                "`+++ b/<path>`, correct @@ hunk headers, and every added line must start with '+'."
            )
        plan_test = str((ctx.reproduction_plan or {}).get("test_path") or "").strip().split("::")[0].lstrip("./")
        if plan_test:
            import re as _re

            patch_files = set(_re.findall(r"^\+\+\+ b/(\S+)", normalized, flags=_re.MULTILINE))
            import logging as _lg

            if not _exists_at_base(ctx, plan_test) and plan_test not in patch_files:
                raise ToolError(
                    f"Your reproduction plan's test_path '{plan_test}' does not exist in the repository "
                    "and is not added by this patch. Include that new test file (with its full content) "
                    "in the SAME unified diff as the source fix, then resubmit."
                )
        # Pre-flight: a NEW regression test must fail with the Sentry exception on unfixed code.
        if plan_test and plan_test in patch_files and not _exists_at_base(ctx, plan_test) \
                and ctx.expected_exception:
            if ctx.repro_precheck_attempts >= 3:
                raise ToolError(
                    "Pre-flight check failed 3 times: the new regression test still does not reproduce the Sentry "
                    "exception on unfixed code. Call escalate_to_human instead of resubmitting."
                )
            ctx.repro_precheck_attempts += 1
            from app.validation.patch_normalize import extract_file_sections

            test_only = extract_file_sections(normalized, {plan_test})
            ws = ctx.session.workspace
            subprocess.run(["git", "add", "-A"], cwd=ws, capture_output=True, check=False)
            saved = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], cwd=ws,
                                   capture_output=True, text=True, check=False).stdout
            subprocess.run(["git", "reset", "-q", "--hard", "HEAD"], cwd=ws, capture_output=True, check=False)
            subprocess.run(["git", "clean", "-fdq"], cwd=ws, capture_output=True, check=False)
            applied = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=ws,
                                     input=test_only, capture_output=True, text=True, check=False)
            try:
                if applied.returncode == 0:
                    res = run_approved_test(ctx, {"target": plan_test})
                    out = f"{res.get('stdout', '')}\n{res.get('stderr', '')}"
                    short = ctx.expected_exception.rsplit(".", 1)[-1]
                    if res.get("exit_code") == 0 or short not in out:
                        raise ToolError(
                            f"Pre-flight check: your new test {plan_test} does not reproduce the Sentry "
                            f"{short} on the UNFIXED code (attempt {ctx.repro_precheck_attempts}/3). "
                            f"Fix the test so it triggers {short}, then resubmit. pytest output tail:\n{out[-2500:]}"
                        )
            finally:
                subprocess.run(["git", "reset", "-q", "--hard", "HEAD"], cwd=ws, capture_output=True, check=False)
                subprocess.run(["git", "clean", "-fdq"], cwd=ws, capture_output=True, check=False)
                if saved.strip():
                    subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=ws, input=saved,
                                   capture_output=True, text=True, check=False)
        ctx.candidate_patch = normalized
        return {
            "accepted": True,
            "normalized": normalized != patch,
            "patch_sha256": hashlib.sha256(normalized.encode()).hexdigest(),
        }

    def escalate_to_human(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        ctx.escalated = True
        ctx.escalation_reason = args.get("reason") or "escalated"
        return {"accepted": True, "escalated": True}

    def inspect_candidate_diff(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        return {"patch": ctx.candidate_patch or ""}

    def apply_candidate_patch(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        patch = args.get("unified_diff") or ctx.candidate_patch
        if not patch:
            raise ToolError("No patch available")
        proc = subprocess.run(
            ["git", "apply", "--check", "--whitespace=nowarn", "-"],
            cwd=ctx.session.workspace,
            input=patch,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            return {"applied": False, "error": proc.stderr}
        proc2 = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=ctx.session.workspace,
            input=patch,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        # Scratch application only (for running tests); the final patch is set
        # exclusively by submit_candidate_patch so its checks cannot be bypassed.
        return {"applied": proc2.returncode == 0, "stderr": proc2.stderr,
                "note": "Applied to scratch workspace only. Call submit_candidate_patch to submit."}

    def run_approved_test(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        # Only allow pytest-style relative targets under tests/
        target = normalize_relpath(args.get("target", "tests"))
        parts = target.split("::")[0].split("/")
        if ".." in parts or "tests" not in parts:
            raise ToolError("Only targets inside a tests/ directory are permitted")
        cmd = ["{python}", "-m", "pytest", "-q", "--tb=short", target]
        if ctx.require_docker_for_tests:
            if ctx.sandbox_manager is None:
                raise ToolError("Sandbox manager required for Docker-isolated test execution")
            try:
                result = ctx.sandbox_manager.run_command(
                    ctx.session, cmd, require_docker=True, timeout=120
                )
            except Exception as exc:  # noqa: BLE001
                raise ToolError(str(exc)) from exc
            return {
                "exit_code": result.exit_code,
                "stdout": result.stdout[-10_000:],
                "stderr": result.stderr[-10_000:],
                "via_docker": result.via_docker,
                "timed_out": result.timed_out,
            }
        from app.sandbox.commands import resolve_command

        cmd = resolve_command(cmd)
        # FIXTURE-only trusted local path
        proc = subprocess.run(
            cmd,
            cwd=ctx.session.workspace,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return {
            "exit_code": proc.returncode,
            "stdout": proc.stdout[-10_000:],
            "stderr": proc.stderr[-10_000:],
            "via_docker": False,
        }

    specs = [
        (
            ToolSpec(
                name="list_files",
                description="List files under a relative repository path",
                parameters=_schema(
                    {
                        "path": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    ["path", "limit"],
                ),
            ),
            list_files,
        ),
        (
            ToolSpec(
                name="search_code",
                description="Search repository code with ripgrep",
                parameters=_schema(
                    {
                        "pattern": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    ["pattern", "path"],
                ),
            ),
            search_code,
        ),
        (
            ToolSpec(
                name="read_file",
                description="Read a slice of a source file",
                parameters=_schema(
                    {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    ["path", "start_line", "end_line"],
                ),
            ),
            read_file,
        ),
        (
            ToolSpec(
                name="inspect_symbol",
                description="Inspect a Python function or class via AST",
                parameters=_schema(
                    {"path": {"type": "string"}, "symbol": {"type": "string"}},
                    ["path", "symbol"],
                ),
            ),
            inspect_symbol,
        ),
        (
            ToolSpec(
                name="find_references",
                description="Find references to a symbol",
                parameters=_schema({"symbol": {"type": "string"}}, ["symbol"]),
            ),
            find_references,
        ),
        (
            ToolSpec(
                name="inspect_git_history",
                description="Show recent git history",
                parameters=_schema(
                    {"path": {"type": "string"}, "limit": {"type": "integer"}},
                    ["path", "limit"],
                ),
            ),
            inspect_git_history,
        ),
        (
            ToolSpec(
                name="inspect_git_diff",
                description="Show git diff against a base",
                parameters=_schema({"base": {"type": "string"}}, ["base"]),
            ),
            inspect_git_diff,
        ),
        (
            ToolSpec(
                name="inspect_existing_tests",
                description="List existing test files",
                parameters=_schema({}, []),
            ),
            inspect_existing_tests,
        ),
        (
            ToolSpec(
                name="inspect_repository_structure",
                description="Show top-level repository structure",
                parameters=_schema({}, []),
            ),
            inspect_repository_structure,
        ),
        (
            ToolSpec(
                name="submit_root_cause",
                description="Submit structured root cause with evidence IDs",
                parameters=_schema(
                    {
                        "exception_explanation": {"type": "string"},
                        "root_cause": {"type": "string"},
                        "affected_files": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "affected_functions": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "supporting_evidence_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "assumptions": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "proposed_minimal_repair": {"type": "string"},
                        "expected_side_effects": {"type": "string"},
                        "remaining_uncertainty": {"type": "string"},
                        "human_escalation_required": {"type": "boolean"},
                    },
                    [
                        "exception_explanation",
                        "root_cause",
                        "affected_files",
                        "affected_functions",
                        "supporting_evidence_ids",
                        "assumptions",
                        "proposed_minimal_repair",
                        "expected_side_effects",
                        "remaining_uncertainty",
                        "human_escalation_required",
                    ],
                ),
            ),
            submit_root_cause,
        ),
        (
            ToolSpec(
                name="submit_reproduction_plan",
                description="Submit how to reproduce the defect",
                parameters=_schema(
                    {
                        "strategy": {"type": "string"},
                        "test_path": {"type": "string"},
                        "commands": {
                            "type": "array",
                            "items": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                    },
                    ["strategy", "test_path", "commands"],
                ),
            ),
            submit_reproduction_plan,
        ),
        (
            ToolSpec(
                name="submit_candidate_patch",
                description="Submit a unified diff candidate patch",
                parameters=_schema({"unified_diff": {"type": "string"}}, ["unified_diff"]),
            ),
            submit_candidate_patch,
        ),
        (
            ToolSpec(
                name="escalate_to_human",
                description="Escalate the issue to a human reviewer",
                parameters=_schema({"reason": {"type": "string"}}, ["reason"]),
            ),
            escalate_to_human,
        ),
        (
            ToolSpec(
                name="inspect_candidate_diff",
                description="Inspect the current candidate patch",
                parameters=_schema({}, []),
            ),
            inspect_candidate_diff,
        ),
        (
            ToolSpec(
                name="apply_candidate_patch",
                description="Apply a candidate unified diff in the workspace",
                parameters=_schema({"unified_diff": {"type": "string"}}, ["unified_diff"]),
            ),
            apply_candidate_patch,
        ),
        (
            ToolSpec(
                name="run_approved_test",
                description="Run an approved pytest target under tests/",
                parameters=_schema({"target": {"type": "string"}}, ["target"]),
            ),
            run_approved_test,
        ),
    ]

    for spec, handler in specs:
        reg.register(spec, handler)
    return reg


# Phase tool allowlists used by the agent engine / workflow
INVESTIGATION_TOOLS = {
    "list_files",
    "search_code",
    "read_file",
    "inspect_symbol",
    "find_references",
    "inspect_git_history",
    "inspect_git_diff",
    "inspect_existing_tests",
    "inspect_repository_structure",
    "submit_root_cause",
    "submit_reproduction_plan",
    "escalate_to_human",
}

PATCH_TOOLS = INVESTIGATION_TOOLS | {
    "submit_candidate_patch",
    "inspect_candidate_diff",
    "apply_candidate_patch",
    "run_approved_test",
}
