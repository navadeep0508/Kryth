"""Regression tests for the model-agnostic harness and code-quality guards."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.harness.capabilities import ModelCapabilities
from agent.harness.environment import (
    detect_project_environment,
    is_protected_file,
    protected_file_kind,
    render_project_environment_block,
)
from agent.harness.session_state import (
    get_session_state,
    mark_file_modified,
    record_file_snapshot,
    reset_session_state,
)
from agent.harness.tool_arguments import PARSE_ERROR_KEY, parse_error_from, parse_tool_arguments
from agent.harness.verification import (
    PostWriteVerifier,
    TurnCompletionGate,
    audit_dom_payload,
    build_dom_audit_script,
    select_diagnostic_lines,
)
from client.response import parse_tool_call_arguments
from config.config import Config, ModelConfig
from hooks.hook_system import HookSystem
from prompts.system import get_system_prompt
from tools.registry import ToolRegistry, create_default_registry


@pytest.fixture(autouse=True)
def _clean_session_state():
    reset_session_state(None)
    yield
    reset_session_state(None)


def _config(tmp_path: Path, **model_kwargs) -> Config:
    return Config(cwd=tmp_path, model=ModelConfig(name="test-model", **model_kwargs))


# SECTION 1 -- model tier adapter


def test_capability_tiers_come_from_metadata_not_model_name():
    compact = ModelCapabilities.from_metadata(context_window=16_000)
    assert compact.tier == "compact"
    assert compact.max_multi_write_files == 2
    assert compact.temperature == 0.2
    assert compact.lean_context is True
    assert compact.strict_steps is True

    small_params = ModelCapabilities.from_metadata(context_window=128_000, parameter_billions=7)
    assert small_params.tier == "compact"

    moe = ModelCapabilities.from_metadata(context_window=128_000, parameter_billions=120)
    assert moe.tier == "standard"
    assert moe.max_multi_write_files == 3
    assert moe.temperature == 0.3

    frontier = ModelCapabilities.from_metadata(context_window=200_000, tier="frontier")
    assert frontier.tier == "frontier"
    assert frontier.max_multi_write_files == 4
    assert frontier.temperature == 0.3


def test_config_metadata_drives_capabilities(tmp_path: Path):
    cfg = _config(tmp_path, context_window=8_000)
    caps = cfg.model_capabilities
    assert caps.tier == "compact"
    assert caps.max_multi_write_files == 2
    assert cfg.effective_temperature == 0.2

    pinned = _config(tmp_path, tier="frontier")
    assert pinned.model_capabilities.tier == "frontier"
    assert pinned.model_capabilities.max_multi_write_files == 4


def test_explicit_temperature_wins_over_tier_default(tmp_path: Path):
    cfg = _config(tmp_path, context_window=8_000, temperature=0.9)
    assert cfg.effective_temperature == 0.9


def test_vision_is_gated_by_capability(tmp_path: Path):
    text_only = _config(tmp_path, context_window=8_000)
    assert text_only.model_capabilities.supports_vision is False

    override = _config(tmp_path, context_window=8_000, supports_vision=True)
    assert override.model_capabilities.supports_vision is True

    declared_no_vision = _config(tmp_path, context_window=200_000, supports_vision=False)
    assert declared_no_vision.model_capabilities.supports_vision is False


# SECTION 2 -- tolerant tool-argument parsing


@pytest.mark.parametrize(
    "raw",
    [
        '{"path": "a.ts", "content": "x"}',
        '```json\n{"path": "a.ts", "content": "x"}\n```',
        'Here is the call:\n{"path": "a.ts", "content": "x"}',
        '{"path": "a.ts", "content": "x",}',
        "{'path': 'a.ts', 'content': 'x'}",
        '{"path": "a.ts", "content": "x", "overwrite": True}',
    ],
)
def test_tolerant_parser_recovers_common_model_mistakes(raw: str):
    parsed = parse_tool_arguments(raw)
    assert parsed.ok
    assert parsed.arguments["path"] == "a.ts"


def test_tolerant_parser_returns_structured_error_not_exception():
    parsed = parse_tool_arguments("{not json at all")
    assert not parsed.ok
    assert PARSE_ERROR_KEY in parsed.arguments
    assert parse_error_from(parsed.arguments)


def test_parser_rejects_non_object_payload():
    parsed = parse_tool_arguments('["a.ts"]')
    assert not parsed.ok
    assert "JSON list" in (parsed.error or "")


def test_response_parser_keeps_error_marker():
    arguments = parse_tool_call_arguments("<<<garbage>>>")
    assert parse_error_from(arguments)
    assert parse_tool_call_arguments('{"path": "a.ts"}') == {"path": "a.ts"}


# SECTION 3 -- protected config/style guard and batch limits


def test_protected_file_detection():
    assert protected_file_kind("package.json") == "package.json"
    assert protected_file_kind("app/globals.css") == "globals.css"
    assert protected_file_kind("next.config.mjs") == "next.config"
    assert protected_file_kind("tailwind.config.ts") == "tailwind.config"
    assert protected_file_kind("src/components/Card.tsx") is None
    assert is_protected_file("tsconfig.json")


@pytest.mark.asyncio
async def test_multi_write_batch_limit_uses_model_capabilities(tmp_path: Path):
    cfg = _config(tmp_path, context_window=8_000)  # compact -> 2 files
    registry = create_default_registry(cfg)
    hooks = HookSystem(cfg)

    files = [{"path": f"src/f{i}.ts", "content": "export const x = 1;\n"} for i in range(3)]
    too_many = await registry.invoke("multi_write", {"files": files}, tmp_path, hooks, None)
    assert too_many.success is False
    assert "at most 2 files" in (too_many.error or "")

    allowed = await registry.invoke("multi_write", {"files": files[:2]}, tmp_path, hooks, None)
    assert allowed.success is True
    assert (tmp_path / "src" / "f0.ts").is_file()
    assert (tmp_path / "src" / "f1.ts").is_file()
    assert not (tmp_path / "src" / "f2.ts").exists()


@pytest.mark.asyncio
async def test_multi_write_blocks_protected_file_until_read(tmp_path: Path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "globals.css").write_text('@import "tailwindcss";\n', encoding="utf-8")
    cfg = _config(tmp_path)
    registry = create_default_registry(cfg)
    hooks = HookSystem(cfg)

    blocked = await registry.invoke(
        "multi_write",
        {
            "files": [
                {
                    "path": "app/globals.css",
                    "content": "@tailwind base;\n@tailwind utilities;\n",
                    "overwrite": True,
                }
            ]
        },
        tmp_path,
        hooks,
        None,
    )
    assert blocked.success is False
    assert "read_file" in (blocked.error or "")
    assert (tmp_path / "app" / "globals.css").read_text(encoding="utf-8") == '@import "tailwindcss";\n'

    read = await registry.invoke("read", {"path": "app/globals.css"}, tmp_path, hooks, None)
    assert read.success is True

    allowed = await registry.invoke(
        "multi_write",
        {
            "files": [
                {
                    "path": "app/globals.css",
                    "content": '@import "tailwindcss";\n@layer base { * { margin: 0; } }\n',
                    "overwrite": True,
                }
            ]
        },
        tmp_path,
        hooks,
        None,
    )
    assert allowed.success is True


@pytest.mark.asyncio
async def test_multi_write_marks_code_files_dirty(tmp_path: Path):
    cfg = _config(tmp_path)
    registry = create_default_registry(cfg)
    hooks = HookSystem(cfg)
    await registry.invoke(
        "multi_write",
        {"files": [{"path": "src/App.tsx", "content": "export default 1;\n"}]},
        tmp_path,
        hooks,
        None,
    )
    assert (tmp_path / "src" / "App.tsx").resolve().as_posix().lower() in {
        path.replace("\\", "/").lower() for path in get_session_state(tmp_path).dirty_code_files
    }


# SECTION 4 -- pre-write environment fingerprinting


def test_environment_fingerprint_detects_tailwind_v4_and_src_layout(tmp_path: Path):
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "dependencies": {"next": "15.0.0", "react": "19.0.0"},
                "devDependencies": {"tailwindcss": "^4.0.0"},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "src" / "app" / "globals.css").write_text(
        '@import "tailwindcss";\n* { margin: 0; padding: 0; }\n', encoding="utf-8"
    )

    env = detect_project_environment(tmp_path)
    assert env.framework.startswith("Next.js")
    assert env.tailwind_version == "v4"
    assert env.app_root == "src/app"
    assert env.uses_src is True
    assert env.unlayered_reset is True

    block = render_project_environment_block(env)
    assert "<project_environment>" in block
    assert "tailwind: v4" in block
    assert "@layer base" in block
    assert "* { margin: 0; padding: 0; }" in block


def test_environment_fingerprint_detects_tailwind_v3(tmp_path: Path):
    (tmp_path / "package.json").write_text(
        json.dumps({"dependencies": {"next": "13.0.0"}, "devDependencies": {"tailwindcss": "^3.4.0"}}),
        encoding="utf-8",
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "globals.css").write_text(
        "@tailwind base;\n@tailwind components;\n@tailwind utilities;\n", encoding="utf-8"
    )
    env = detect_project_environment(tmp_path)
    assert env.tailwind_version == "v3"
    assert env.app_root == "app"
    assert "@tailwind base;" in render_project_environment_block(env)


# SECTION 5 -- post-write verification and retry loop


class _FakeRunner:
    def __init__(self, returncode: int, stderr: str) -> None:
        self.returncode = returncode
        self.stderr = stderr
        self.calls = 0

    def __call__(self, command, cwd, timeout):
        self.calls += 1
        return subprocess.CompletedProcess(command, self.returncode, "", self.stderr)


def _ts_project(tmp_path: Path) -> Path:
    (tmp_path / "tsconfig.json").write_text("{}", encoding="utf-8")
    source = tmp_path / "src" / "App.tsx"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("export const a = ;\n", encoding="utf-8")
    mark_file_modified(tmp_path, source)
    return source


@pytest.mark.asyncio
async def test_gate_blocks_completion_then_halts_on_repeated_error(tmp_path: Path):
    source = _ts_project(tmp_path)
    stderr = "\n".join(
        [f"src/App.tsx({i},1): error TS1005: ';' expected." for i in range(1, 30)]
    )
    runner = _FakeRunner(1, stderr)
    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(tmp_path, runner=runner, max_lines=15),
    )

    first = await gate.check()
    assert first.blocked is True
    assert first.halted is False
    assert first.feedback is not None
    diagnostic_lines = [line for line in first.feedback.splitlines() if "error TS1005" in line]
    assert 0 < len(diagnostic_lines) <= 15

    second = await gate.check()
    assert second.blocked is True
    assert second.halted is True
    assert "Halted" in (second.feedback or "")


@pytest.mark.asyncio
async def test_gate_clears_dirty_files_when_check_passes(tmp_path: Path):
    _ts_project(tmp_path)
    runner = _FakeRunner(0, "")
    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(tmp_path, runner=runner, max_lines=15),
    )
    result = await gate.check()
    assert result.blocked is False
    assert get_session_state(tmp_path).dirty_code_files == set()
    assert runner.calls == 1


@pytest.mark.asyncio
async def test_gate_halts_after_max_attempts_with_changing_errors(tmp_path: Path):
    _ts_project(tmp_path)
    outputs = iter(
        [
            "src/App.tsx(1,1): error TS1005: first",
            "src/App.tsx(2,1): error TS1005: second",
            "src/App.tsx(3,1): error TS1005: third",
        ]
    )

    class _ChangingRunner:
        calls = 0

        def __call__(self, command, cwd, timeout):
            self.calls += 1
            return subprocess.CompletedProcess(command, 1, "", next(outputs))

    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(tmp_path, runner=_ChangingRunner(), max_lines=15),
        max_attempts=3,
    )
    results = [await gate.check() for _ in range(3)]
    assert [r.blocked for r in results] == [True, True, True]
    assert results[-1].halted is True


def test_select_diagnostic_lines_caps_output():
    output = "\n".join(f"src/file{i}.ts({i},1): error TS1: bad" for i in range(50))
    assert len(select_diagnostic_lines(output, 15)) == 15


def test_dom_audit_flags_overlay_padding_and_overflow():
    findings = audit_dom_payload(
        {
            "next_error_overlay": True,
            "has_main": True,
            "main_padding_left": "0px",
            "main_padding_right": "0px",
            "scroll_width": 1600,
            "inner_width": 1280,
        }
    )
    codes = {finding.code for finding in findings}
    assert codes == {"nextjs-error-overlay", "main-no-padding", "horizontal-overflow"}
    assert "max-w-7xl" in next(f.message for f in findings if f.code == "main-no-padding")

    clean = audit_dom_payload(
        {
            "next_error_overlay": False,
            "has_main": True,
            "main_padding_left": "24px",
            "main_padding_right": "24px",
            "scroll_width": 1280,
            "inner_width": 1280,
        }
    )
    assert clean == []
    assert "nextjs-portal" in build_dom_audit_script()


@pytest.mark.asyncio
async def test_gate_uses_dom_evaluator_for_text_only_models(tmp_path: Path):
    source = tmp_path / "src" / "App.tsx"
    source.parent.mkdir(parents=True)
    source.write_text("export default 1;\n", encoding="utf-8")
    mark_file_modified(tmp_path, source)

    async def evaluator(script: str):
        assert "nextjs-portal" in script
        return {
            "next_error_overlay": False,
            "has_main": True,
            "main_padding_left": "0px",
            "main_padding_right": "16px",
            "scroll_width": 100,
            "inner_width": 100,
        }

    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(tmp_path, allow_execution=False),
        dom_evaluator=evaluator,
    )
    result = await gate.check()
    assert result.blocked is True
    assert "main-no-padding" in (result.feedback or "")


# SECTION 6 -- rolling context compaction and prompt shape


def test_rolling_compaction_preserves_goal_environment_files_and_error(tmp_path: Path):
    from context.manager import ContextManager

    manager = ContextManager(_config(tmp_path), None)
    manager.set_project_environment("<project_environment>\ntailwind: v4\n</project_environment>")
    mark_file_modified(tmp_path, tmp_path / "src" / "App.tsx")

    manager.add_user_message("Build a dashboard with a stats grid")
    for index in range(12):
        manager.add_assistant_message(f"step {index} " + ("x" * 700))
        manager.add_tool_result(f"call-{index}", f"line {index}\nmore output\n" * 40)
    manager.add_tool_result("call-error", "Error: tsc failed at src/App.tsx:12")

    stats = manager.rolling_compact(keep_recent_messages=4)
    assert stats["tool_results"] > 0

    contents = "\n".join(str(message.get("content") or "") for message in manager.get_messages())
    assert "Build a dashboard with a stats grid" in contents
    assert "tailwind: v4" in contents
    assert "App.tsx" in contents
    assert "tsc failed" in contents
    assert "[Compacted old tool output]" in contents


def test_system_prompt_contains_concise_code_contract(tmp_path: Path):
    cfg = _config(tmp_path)
    prompt = get_system_prompt(cfg, tools=create_default_registry(cfg).get_tools())
    assert "Code Generation Contract" in prompt
    assert "max-w-7xl mx-auto px-6 py-8" in prompt
    assert "Never add an unlayered" in prompt
    assert "Compute every count and percentage from the source array" in prompt
    assert "fs.writeFile" not in prompt


def test_compact_tier_prompt_is_lean(tmp_path: Path):
    standard_cfg = _config(tmp_path, context_window=200_000)
    compact_cfg = _config(tmp_path, context_window=8_000)
    standard = get_system_prompt(standard_cfg, tools=create_default_registry(standard_cfg).get_tools())
    compact = get_system_prompt(compact_cfg, tools=create_default_registry(compact_cfg).get_tools())
    assert "Browser Automation & Intent Routing" in standard
    assert "Browser Automation & Intent Routing" not in compact
    assert "Execution Discipline (small model)" in compact
    assert "Code Generation Contract" in compact
    assert len(compact) < len(standard)


# SECTION 7 -- resilient edit_file


@pytest.mark.asyncio
async def test_edit_requires_a_read_first(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.edit import EditTool

    target = tmp_path / "app.py"
    target.write_text("value = 1\n", encoding="utf-8")
    tool = EditTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation({"path": "app.py", "old_string": "value = 1", "new_string": "value = 2"}, tmp_path)
    )
    assert result.success is False
    assert "has not been read" in (result.error or "")
    assert result.metadata.get("read_required") is True


@pytest.mark.asyncio
async def test_edit_rejects_externally_changed_file(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.edit import EditTool

    target = tmp_path / "app.py"
    target.write_text("value = 1\n", encoding="utf-8")
    record_file_snapshot(tmp_path, target, "value = 1\n")
    target.write_text("value = 9\n", encoding="utf-8")

    tool = EditTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation({"path": "app.py", "old_string": "value = 1", "new_string": "value = 2"}, tmp_path)
    )
    assert result.success is False
    assert "changed since it was last read" in (result.error or "")
    assert result.metadata.get("stale") is True


@pytest.mark.asyncio
async def test_edit_fuzzy_hint_shows_closest_block_with_line_numbers(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.edit import EditTool

    content = "\n".join(
        [
            "import os",
            "",
            "def total(items):",
            "    count = len(items)",
            "    return count + 1",
            "",
            "print(total([1, 2]))",
        ]
    ) + "\n"
    target = tmp_path / "calc.py"
    target.write_text(content, encoding="utf-8")
    record_file_snapshot(tmp_path, target, content)

    wrong = "def total(items):\n    count = len(items)\n    return count + 2"
    tool = EditTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation({"path": "calc.py", "old_string": wrong, "new_string": "x = 0"}, tmp_path)
    )
    assert result.success is False
    message = result.error or ""
    assert "old_string not found" in message
    assert "Closest match" in message
    assert "calc.py:3-5" in message
    assert "|    return count + 1" in message
    assert "Do not rewrite the whole file" in message


@pytest.mark.asyncio
async def test_edit_blocks_large_delete_unless_allowed(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.edit import EditTool

    content = "\n".join(f"value_{index} = {index}" for index in range(40)) + "\n"
    target = tmp_path / "big.py"
    target.write_text(content, encoding="utf-8")
    record_file_snapshot(tmp_path, target, content)
    tool = EditTool(Config(cwd=tmp_path))

    blocked = await tool.execute(
        ToolInvocation({"path": "big.py", "old_string": content, "new_string": "value = 0\n"}, tmp_path)
    )
    assert blocked.success is False
    assert "deletes" in (blocked.error or "")
    assert "allow_large_delete=true" in (blocked.error or "")

    allowed = await tool.execute(
        ToolInvocation(
            {
                "path": "big.py",
                "old_string": content,
                "new_string": "value = 0\n",
                "allow_large_delete": True,
            },
            tmp_path,
        )
    )
    assert allowed.success is True


@pytest.mark.asyncio
async def test_edit_blocks_truncation_placeholder(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.edit import EditTool

    content = "def run():\n    return 1\n"
    target = tmp_path / "run.py"
    target.write_text(content, encoding="utf-8")
    record_file_snapshot(tmp_path, target, content)
    tool = EditTool(Config(cwd=tmp_path))
    result = await tool.execute(
        ToolInvocation(
            {"path": "run.py", "old_string": "return 1", "new_string": "# ... rest of file"},
            tmp_path,
        )
    )
    assert result.success is False
    assert "truncation placeholder" in (result.error or "")
    assert result.metadata.get("truncation_placeholder") is True


# SECTION 8 -- stub detector


@pytest.mark.asyncio
async def test_verifier_blocks_todo_and_empty_handlers(tmp_path: Path):
    cfg = _config(tmp_path)
    registry = create_default_registry(cfg)
    hooks = HookSystem(cfg)
    content = (
        "export function Card() {\n"
        "  // TODO: load real data\n"
        "  return <button onClick={() => {}}>Save</button>;\n"
        "}\n"
    )
    written = await registry.invoke(
        "write", {"path": "src/components/Card.tsx", "content": content}, tmp_path, hooks, None
    )
    assert written.success is True
    target = (tmp_path / "src" / "components" / "Card.tsx").resolve()

    verifier = PostWriteVerifier(
        tmp_path, allow_execution=False, check_imports=False, run_targeted_tests=False
    )
    outcomes = await verifier.verify([target])
    assert [outcome.name for outcome in outcomes] == ["stub-check"]
    joined = "\n".join(outcomes[0].lines)
    assert "TODO" in joined
    assert "empty-handler" in joined

    gate = TurnCompletionGate(
        tmp_path, verifier=verifier, check_orphans=False, allow_stubs=True
    )
    assert (await gate.check()).blocked is False


@pytest.mark.asyncio
async def test_verifier_allows_requested_skeleton(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.write import WriteFileTool

    target = tmp_path / "skeleton.py"
    tool = WriteFileTool(Config(cwd=tmp_path))
    await tool.execute(
        ToolInvocation(
            {"path": "skeleton.py", "content": "def handler():\n    raise NotImplementedError()\n"},
            tmp_path,
        )
    )
    verifier = PostWriteVerifier(
        tmp_path, allow_execution=False, check_imports=False, run_targeted_tests=False
    )
    assert await verifier.verify([target], allow_stubs=True) == []


# SECTION 9 -- hallucinated package guard


def test_missing_package_import_is_reported_with_file_line(tmp_path: Path):
    from agent.harness.code_analysis import find_missing_packages

    (tmp_path / "package.json").write_text(
        json.dumps({"dependencies": {"react": "19.0.0"}}), encoding="utf-8"
    )
    source = tmp_path / "src" / "App.tsx"
    source.parent.mkdir(parents=True)
    source.write_text(
        "import React from 'react';\nimport _ from 'lodash';\n\nexport default function App() { return <div />; }\n",
        encoding="utf-8",
    )
    missing = find_missing_packages(tmp_path, [source])
    assert len(missing) == 1
    assert "App.tsx:2" in missing[0]
    assert "lodash" in missing[0]


@pytest.mark.asyncio
async def test_verifier_fails_fast_on_unknown_package(tmp_path: Path):
    (tmp_path / "tsconfig.json").write_text("{}", encoding="utf-8")
    (tmp_path / "package.json").write_text(
        json.dumps({"dependencies": {"react": "19.0.0"}}), encoding="utf-8"
    )
    source = tmp_path / "src" / "App.tsx"
    source.parent.mkdir(parents=True)
    source.write_text("import axios from 'axios';\n", encoding="utf-8")
    mark_file_modified(tmp_path, source)

    runner = _FakeRunner(0, "")
    verifier = PostWriteVerifier(
        tmp_path, runner=runner, check_stubs=False, run_targeted_tests=False
    )
    outcomes = await verifier.verify([source])
    assert [outcome.name for outcome in outcomes] == ["dependency-check"]
    assert "axios" in outcomes[0].lines[0]
    assert runner.calls == 0


def test_python_missing_package_is_reported(tmp_path: Path):
    from agent.harness.code_analysis import find_missing_packages

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndependencies = ["fastapi>=0.110", "pydantic"]\n',
        encoding="utf-8",
    )
    source = tmp_path / "service.py"
    source.write_text("import fastapi\nimport requests\n", encoding="utf-8")
    missing = find_missing_packages(tmp_path, [source])
    assert len(missing) == 1
    assert "requests" in missing[0]
    assert "service.py:2" in missing[0]


# SECTION 10 -- orphaned file detector


def test_orphaned_component_is_reported_then_cleared_when_imported(tmp_path: Path):
    from agent.harness.code_analysis import find_orphaned_files

    card = tmp_path / "src" / "components" / "Card.tsx"
    card.parent.mkdir(parents=True)
    card.write_text("export function Card() { return <div />; }\n", encoding="utf-8")

    findings = find_orphaned_files(tmp_path, [card])
    assert len(findings) == 1
    assert "never imported" in findings[0].hint

    page = tmp_path / "src" / "app" / "page.tsx"
    page.parent.mkdir(parents=True)
    page.write_text(
        "import { Card } from '../components/Card';\nexport default function Page() { return <Card />; }\n",
        encoding="utf-8",
    )
    assert find_orphaned_files(tmp_path, [card]) == []


def test_entry_and_test_files_are_never_orphans(tmp_path: Path):
    from agent.harness.code_analysis import find_orphaned_files

    page = tmp_path / "src" / "app" / "page.tsx"
    page.parent.mkdir(parents=True)
    page.write_text("export default function Page() { return null; }\n", encoding="utf-8")
    test_file = tmp_path / "src" / "lib" / "math.test.ts"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("test('x', () => {});\n", encoding="utf-8")
    assert find_orphaned_files(tmp_path, [page, test_file]) == []


@pytest.mark.asyncio
async def test_gate_blocks_turn_completion_on_orphan(tmp_path: Path):
    helper = tmp_path / "src" / "lib" / "formatMoney.ts"
    helper.parent.mkdir(parents=True)
    helper.write_text("export const formatMoney = (n: number) => `$${n}`;\n", encoding="utf-8")
    get_session_state(tmp_path).created_files.append(str(helper.resolve()))

    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(
            tmp_path, allow_execution=False, check_imports=False, check_stubs=False, run_targeted_tests=False
        ),
    )
    result = await gate.check()
    assert result.blocked is True
    assert "orphaned-file" in (result.feedback or "")


# SECTION 11 -- action-loop spiral breaker


def test_loop_guard_flags_repeated_failing_call():
    from agent.harness.loop_guard import ActionLoopGuard

    guard = ActionLoopGuard()
    for _ in range(2):
        guard.record_call("edit", {"path": "a.py", "old_string": "x"})
        guard.record_result(success=False, error="old_string not found in a.py")
    verdict = guard.verdict()
    assert verdict is not None
    assert verdict.reason == "repeated_failing_call"
    assert "edit" in verdict.message


def test_loop_guard_flags_oscillating_errors():
    from agent.harness.loop_guard import ActionLoopGuard

    guard = ActionLoopGuard()
    errors = ["TS2322: type mismatch", "TS1005: expected semicolon"]
    for index in range(4):
        guard.record_call("edit", {"path": f"f{index}.ts"})
        guard.record_result(success=False, error=errors[index % 2])
    verdict = guard.verdict()
    assert verdict is not None
    assert verdict.reason == "oscillating_errors"


def test_loop_guard_stays_quiet_on_varied_success():
    from agent.harness.loop_guard import ActionLoopGuard

    guard = ActionLoopGuard()
    guard.record_call("read", {"path": "a.py"})
    guard.record_result(success=True, error=None)
    guard.record_call("write", {"path": "b.py"})
    guard.record_result(success=False, error="one failure")
    assert guard.verdict() is None
    assert "Loop Breaker" in __import__("agent.harness.loop_guard", fromlist=["reflection_prompt"]).reflection_prompt(
        __import__("agent.harness.loop_guard", fromlist=["LoopVerdict"]).LoopVerdict(
            reason="repeated_failing_call", message="stop", attempts=2
        )
    )


# SECTION 12 -- live evaluate_js DOM audit


def _browser_tool(tmp_path: Path, result_payload: dict, captured: dict):
    from tools.browser.webview_tool import InternalBrowserTool

    async def dispatch(action, params):
        captured["action"] = action
        captured["params"] = params
        return result_payload

    tool = InternalBrowserTool(Config(cwd=tmp_path))
    tool.set_dispatcher(dispatch)
    return tool


@pytest.mark.asyncio
async def test_browser_tool_audits_live_preview_with_evaluate(tmp_path: Path):
    captured: dict = {}
    tool = _browser_tool(
        tmp_path,
        {
            "ok": True,
            "text": json.dumps(
                {
                    "next_error_overlay": True,
                    "has_main": True,
                    "main_padding_left": "0px",
                    "main_padding_right": "24px",
                    "scroll_width": 1500,
                    "inner_width": 1200,
                }
            ),
            "console_errors": ["[window.onerror] TypeError: x is undefined"],
        },
        captured,
    )
    payload = await tool.audit_page_dom()
    assert captured["action"] == "evaluate"
    assert "nextjs-portal" in captured["params"]["script"]
    assert payload is not None

    codes = {finding.code for finding in audit_dom_payload(payload)}
    assert codes == {"nextjs-error-overlay", "main-no-padding", "horizontal-overflow", "runtime-error"}


@pytest.mark.asyncio
async def test_gate_uses_live_preview_evaluator_and_reports_runtime_error(tmp_path: Path):
    captured: dict = {}
    source = tmp_path / "src" / "App.tsx"
    source.parent.mkdir(parents=True)
    source.write_text("export default 1;\n", encoding="utf-8")
    mark_file_modified(tmp_path, source)

    tool = _browser_tool(
        tmp_path,
        {
            "ok": True,
            "text": json.dumps(
                {
                    "next_error_overlay": False,
                    "has_main": True,
                    "main_padding_left": "24px",
                    "main_padding_right": "24px",
                    "scroll_width": 1200,
                    "inner_width": 1200,
                }
            ),
            "console_errors": ["[unhandledrejection] boom"],
        },
        captured,
    )

    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(tmp_path, allow_execution=False, check_imports=False, check_stubs=False, run_targeted_tests=False),
        dom_evaluator=tool.audit_page_dom,
        check_orphans=False,
    )
    result = await gate.check()
    assert result.blocked is True
    assert "runtime-error" in (result.feedback or "")
    assert "boom" in (result.feedback or "")


@pytest.mark.asyncio
async def test_browser_evaluate_requires_script(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.browser.webview_tool import InternalBrowserTool

    tool = InternalBrowserTool(Config(cwd=tmp_path))
    tool.set_dispatcher(lambda *_: None)  # type: ignore[arg-type]
    result = await tool.execute(ToolInvocation({"action": "evaluate"}, tmp_path))
    assert result.success is False
    assert "requires a non-empty 'script'" in (result.error or "")


# SECTION 13 -- targeted regression tests


@pytest.mark.asyncio
async def test_verifier_runs_matching_unit_tests_for_logic_change(tmp_path: Path):
    logic = tmp_path / "src" / "lib" / "math_utils.py"
    logic.parent.mkdir(parents=True)
    logic.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_math_utils.py").write_text("def test_add():\n    assert True\n", encoding="utf-8")

    class _RecordingRunner(_FakeRunner):
        def __init__(self) -> None:
            super().__init__(1, "tests/test_math_utils.py:3: AssertionError")
            self.commands: list[list[str]] = []

        def __call__(self, command, cwd, timeout):
            self.commands.append(list(command))
            return super().__call__(command, cwd, timeout)

    runner = _RecordingRunner()
    verifier = PostWriteVerifier(
        tmp_path, runner=runner, check_imports=False, check_stubs=False, run_targeted_tests=True
    )
    outcomes = await verifier.verify([logic])
    targeted = [outcome for outcome in outcomes if outcome.name == "pytest-targeted"]
    assert targeted, [outcome.name for outcome in outcomes]
    assert targeted[0].ok is False
    assert any("-m" in command and "pytest" in command for command in runner.commands)


# SECTION 14 -- dependency versions in the environment block


def test_environment_block_lists_core_package_versions(tmp_path: Path):
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "dependencies": {"next": "15.2.1", "react": "19.1.0", "zod": "^3.23.8"},
                "devDependencies": {"tailwindcss": "^4.1.0"},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "globals.css").write_text('@import "tailwindcss";\n', encoding="utf-8")
    block = render_project_environment_block(detect_project_environment(tmp_path))
    assert "installed_versions:" in block
    assert "next 15.2.1" in block
    assert "react 19.1.0" in block
    assert "tailwindcss ^4.1.0" in block
    assert "Use these versions only" in block


# SECTION 15 -- external browser target, write truncation guard, gate crashes


@pytest.mark.asyncio
async def test_external_browser_target_skips_dom_audit_without_blocking(tmp_path: Path):
    captured: dict = {}
    tool = _browser_tool(
        tmp_path,
        {"ok": False, "error": "Unsupported external extension action: evaluate"},
        captured,
    )
    assert await tool.audit_page_dom() is None

    source = tmp_path / "src" / "App.tsx"
    source.parent.mkdir(parents=True)
    source.write_text("export default 1;\n", encoding="utf-8")
    mark_file_modified(tmp_path, source)

    gate = TurnCompletionGate(
        tmp_path,
        verifier=PostWriteVerifier(
            tmp_path,
            allow_execution=False,
            check_imports=False,
            check_stubs=False,
            run_targeted_tests=False,
        ),
        dom_evaluator=tool.audit_page_dom,
        check_orphans=False,
    )
    result = await gate.check()
    assert result.blocked is False, result.feedback
    assert "dom-audit" in result.checks


@pytest.mark.asyncio
async def test_write_refuses_large_unseen_overwrite(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.write import WriteFileTool

    path = tmp_path / "app.py"
    original = "\n".join(f"value_{index} = {index}" for index in range(40)) + "\n"
    path.write_text(original, encoding="utf-8")

    result = await WriteFileTool(Config(cwd=tmp_path)).execute(
        ToolInvocation({"path": "app.py", "content": "value = 1\n", "overwrite": True}, tmp_path)
    )
    assert result.success is False
    assert "has not been read in this session" in (result.error or "")
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.asyncio
async def test_write_refuses_large_deletion_after_read(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.write import WriteFileTool

    path = tmp_path / "app.py"
    original = "\n".join(f"value_{index} = {index}" for index in range(40)) + "\n"
    path.write_text(original, encoding="utf-8")
    record_file_snapshot(tmp_path, path, original)

    result = await WriteFileTool(Config(cwd=tmp_path)).execute(
        ToolInvocation({"path": "app.py", "content": "value = 1\n", "overwrite": True}, tmp_path)
    )
    assert result.success is False
    assert "allow_large_delete" in (result.error or "")
    assert path.read_text(encoding="utf-8") == original

    allowed = await WriteFileTool(Config(cwd=tmp_path)).execute(
        ToolInvocation(
            {
                "path": "app.py",
                "content": "value = 1\n",
                "overwrite": True,
                "allow_large_delete": True,
            },
            tmp_path,
        )
    )
    assert allowed.success is True, allowed.error
    assert path.read_text(encoding="utf-8") == "value = 1\n"


@pytest.mark.asyncio
async def test_write_refuses_truncation_placeholder(tmp_path: Path):
    from tools.base import ToolInvocation
    from tools.core.write import WriteFileTool

    path = tmp_path / "component.tsx"
    original = "export default function App() {\n  return null;\n}\n"
    path.write_text(original, encoding="utf-8")
    record_file_snapshot(tmp_path, path, original)

    result = await WriteFileTool(Config(cwd=tmp_path)).execute(
        ToolInvocation(
            {
                "path": "component.tsx",
                "content": "export default function App() {\n  // ... existing code\n}\n",
                "overwrite": True,
            },
            tmp_path,
        )
    )
    assert result.success is False
    assert "truncation placeholder" in (result.error or "")
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.asyncio
async def test_gate_crash_is_surfaced_not_swallowed():
    from agent.agent import Agent

    class _BoomGate:
        async def check(self, **_kwargs):
            raise ValueError("bad audit regex")

    class _Recorder:
        def __init__(self) -> None:
            self.errors: list[tuple[str, dict]] = []

        def record_error(self, topic, detail=None):
            self.errors.append((topic, detail or {}))

    agent = Agent.__new__(Agent)
    agent.session = SimpleNamespace(context_manager=object())
    agent._turn_gate = _BoomGate()
    agent.execution_recorder = _Recorder()

    result = await agent._check_before_completion()
    assert result is not None
    assert result.blocked is False
    assert "ValueError" in (result.warning or "")
    assert "not verified" in (result.warning or "")
    assert agent.execution_recorder.errors
    assert agent._gate_failure and "bad audit regex" in agent._gate_failure
