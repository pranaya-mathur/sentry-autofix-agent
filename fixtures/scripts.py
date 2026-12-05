"""Deterministic scripted LLM steps for fixture scenarios.

These scripts are ONLY for FIXTURE/tests — never production defaults.
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path

from app.agent.providers.base import ModelResponse, ToolCall
from app.agent.providers.scripted import ScriptStep


def _unified_diff(path: str, original: str, updated: str) -> str:
    diff = difflib.unified_diff(
        original.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    )
    body = "".join(diff)
    # git apply expects diff --git header
    return f"diff --git a/{path} b/{path}\n{body}"


def _fix_users(workspace: Path, mutator) -> str:  # type: ignore[no-untyped-def]
    path = "src/demo_backend/users.py"
    fp = workspace / path
    original = fp.read_text(encoding="utf-8")
    updated = mutator(original)
    return _unified_diff(path, original, updated)


def _fix_profiles(workspace: Path, mutator) -> str:  # type: ignore[no-untyped-def]
    path = "src/demo_backend/profiles.py"
    fp = workspace / path
    original = fp.read_text(encoding="utf-8")
    updated = mutator(original)
    return _unified_diff(path, original, updated)


def patch_for_scenario(scenario: str, workspace: Path) -> str:
    if scenario == "null_reference":
        return _fix_users(
            workspace,
            lambda s: s.replace(
                '    """Null-reference defect: does not guard against None user."""\n'
                '    return user["name"].strip()\n',
                '    """Null-reference defect: does not guard against None user."""\n'
                "    if user is None:\n"
                '        return ""\n'
                '    return user["name"].strip()\n',
            ),
        )
    if scenario == "missing_key":
        return _fix_users(
            workspace,
            lambda s: s.replace("    return prefs[key]\n", "    return prefs.get(key)\n"),
        )
    if scenario == "type_conversion":
        return _fix_users(
            workspace,
            lambda s: s.replace(
                '    """Type conversion defect: fails on blank strings."""\n    return int(raw)\n',
                '    """Type conversion defect: fails on blank strings."""\n'
                '    if raw is None or str(raw).strip() == "":\n'
                '        raise ValueError("age is required")\n'
                "    return int(raw)\n",
            ),
        )
    if scenario == "api_parse":
        return _fix_users(
            workspace,
            lambda s: s.replace(
                '    """Malformed API response handling defect."""\n'
                '    return payload["data"]["status"].lower()\n',
                '    """Malformed API response handling defect."""\n'
                '    data = payload.get("data") or {}\n'
                '    status = data.get("status")\n'
                "    if not isinstance(status, str):\n"
                '        raise ValueError("missing status")\n'
                "    return status.lower()\n",
            ),
        )
    if scenario == "boundary":
        return _fix_users(
            workspace,
            lambda s: s.replace(
                "        return value  # bug: should return 100\n",
                "        return 100\n",
            ),
        )
    if scenario == "multifile":
        return _fix_profiles(
            workspace,
            lambda s: s.replace(
                "    # Bug: title may be None; should default\n"
                '    return f"{title.upper()}::{label}"\n',
                '    safe_title = title or "profile"\n'
                '    return f"{safe_title.upper()}::{label}"\n',
            ),
        )
    return patch_for_scenario("null_reference", workspace)


SCENARIO_META = {
    "null_reference": (
        "TypeError when user is None",
        "tests/test_regression_null.py",
        "src/demo_backend/users.py",
        "get_display_name",
    ),
    "missing_key": (
        "KeyError on missing preference key",
        "tests/test_regression_key.py",
        "src/demo_backend/users.py",
        "get_preference",
    ),
    "type_conversion": (
        "ValueError on blank age string",
        "tests/test_regression_age.py",
        "src/demo_backend/users.py",
        "parse_age",
    ),
    "api_parse": (
        "KeyError on malformed API payload",
        "tests/test_regression_api.py",
        "src/demo_backend/users.py",
        "parse_api_status",
    ),
    "boundary": (
        "Incorrect upper boundary for percentage",
        "tests/test_regression_boundary.py",
        "src/demo_backend/users.py",
        "clamp_percentage",
    ),
    "multifile": (
        "AttributeError when title is None",
        "tests/test_regression_profile.py",
        "src/demo_backend/profiles.py",
        "build_profile_card",
    ),
}


def _root_cause(
    *,
    explanation: str,
    root: str,
    files: list[str],
    functions: list[str],
    repair: str,
) -> dict:
    return {
        "exception_explanation": explanation,
        "root_cause": root,
        "affected_files": files,
        "affected_functions": functions,
        "supporting_evidence_ids": ["PLACEHOLDER"],
        "assumptions": ["Fixture scenario"],
        "proposed_minimal_repair": repair,
        "expected_side_effects": "None",
        "remaining_uncertainty": "Low",
        "human_escalation_required": False,
    }


def scenario_script(scenario: str, workspace: Path) -> list[ScriptStep]:
    if scenario in {
        "operational",
        "prohibited_modification",
        "unreproducible",
        "ambiguous_mapping",
    }:
        return [
            ScriptStep(
                tool_calls=[
                    (
                        "escalate_to_human",
                        {"reason": f"Scenario {scenario} requires human escalation"},
                    )
                ]
            )
        ]

    if scenario == "already_fixed":
        return [
            ScriptStep(
                tool_calls=[
                    (
                        "escalate_to_human",
                        {"reason": "Defect already fixed on target branch"},
                    )
                ]
            )
        ]

    if scenario not in SCENARIO_META:
        scenario = "null_reference"

    explanation, test_path, file_path, func = SCENARIO_META[scenario]
    patch = patch_for_scenario(scenario, workspace)
    return [
        ScriptStep(
            tool_calls=[
                ("inspect_repository_structure", {}),
                ("read_file", {"path": file_path, "start_line": 1, "end_line": 80}),
            ]
        ),
        ScriptStep(
            tool_calls=[
                (
                    "submit_root_cause",
                    _root_cause(
                        explanation=explanation,
                        root=f"Defect in {func}",
                        files=[file_path],
                        functions=[func],
                        repair=f"Minimal guard/fix in {func}",
                    ),
                )
            ]
        ),
        ScriptStep(
            tool_calls=[
                (
                    "submit_reproduction_plan",
                    {
                        "strategy": "Focused regression pytest",
                        "test_path": test_path,
                        "commands": [["{python}", "-m", "pytest", "-q", test_path]],
                    },
                ),
                ("submit_candidate_patch", {"unified_diff": patch}),
            ]
        ),
    ]


class DynamicScenarioProvider:
    """Scripted provider that injects real evidence IDs into submit_root_cause."""

    def __init__(self, scenario: str, workspace: Path) -> None:
        self._inner_steps = scenario_script(scenario, workspace)
        self.scenario = scenario
        self.workspace = workspace
        self.index = 0
        self._evidence_ids: list[str] = []

    def complete(
        self,
        *,
        instructions: str,
        input_messages: list,
        tools: list,
        model: str | None = None,
        timeout: float | None = None,
    ) -> ModelResponse:
        for msg in input_messages or []:
            if isinstance(msg, dict) and msg.get("type") == "function_call_output":
                try:
                    data = json.loads(msg.get("output") or "{}")
                    payload = data.get("data") or {}
                    eid = payload.get("evidence_id")
                    if eid:
                        self._evidence_ids.append(eid)
                except Exception:  # noqa: BLE001
                    pass

        if self.index >= len(self._inner_steps):
            return ModelResponse(output_text="done", tool_calls=[])
        step = self._inner_steps[self.index]
        self.index += 1
        calls: list[ToolCall] = []
        raw: list[dict] = []
        for i, (name, args) in enumerate(step.tool_calls):
            args = dict(args)
            if name == "submit_root_cause":
                ids = self._evidence_ids[:1] or ["ev_missing"]
                args["supporting_evidence_ids"] = ids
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
