"""Reusable, isolated KRYTH agent tool self-test runner (`agent_self_test`).

Tests core non-browser agent capabilities inside ``.kryth/agent-test-temp/``
with guaranteed cleanup, exact result-count integrity, and both Markdown and
JSON report generation. Browser actions are explicitly excluded.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from config.config import Config
from hooks.hook_system import HookSystem
from tools.core.error_recovery import ErrorCategory, ErrorRecoveryEngine
from tools.core.shells import ShellType, detect_command_shell_conflict, select_shell
from tools.core.test_runner import TestRunnerTool
from tools.registry import ToolRegistry, create_default_registry
from utils.paths import is_within

ALLOWED_STATUSES = frozenset({"PASS", "FAIL", "BLOCKED", "UNTESTED", "NOT APPLICABLE"})


@dataclass
class SelfTestRecord:
    test_id: str
    tool_name: str
    category: str
    status: str
    result: str
    duration_ms: int = 0
    exit_code: int | None = None
    error_category: str | None = None
    recovery_action: str | None = None
    cleanup_action: str | None = None


@dataclass
class SelfTestReport:
    workspace: str
    temp_dir: str
    records: list[SelfTestRecord] = field(default_factory=list)
    cleanup: dict[str, Any] = field(default_factory=dict)
    git_status_before: list[str] = field(default_factory=list)
    git_status_after: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        summary = {
            "PASS": 0,
            "FAIL": 0,
            "BLOCKED": 0,
            "UNTESTED": 0,
            "NOT_APPLICABLE": 0,
            "TOTAL": len(self.records),
        }
        for rec in self.records:
            if rec.status == "NOT APPLICABLE":
                summary["NOT_APPLICABLE"] += 1
            elif rec.status in summary:
                summary[rec.status] += 1
        return summary

    def to_dict(self) -> dict[str, Any]:
        counts = self.counts()
        assert (
            counts["PASS"]
            + counts["FAIL"]
            + counts["BLOCKED"]
            + counts["UNTESTED"]
            + counts["NOT_APPLICABLE"]
            == counts["TOTAL"]
        )
        return {
            "workspace": self.workspace,
            "temp_dir": self.temp_dir,
            "counts": counts,
            "records": [asdict(r) for r in self.records],
            "cleanup": self.cleanup,
            "git_status_before": self.git_status_before,
            "git_status_after": self.git_status_after,
        }

    def to_markdown(self) -> str:
        counts = self.counts()
        lines = [
            "| Tool / Action | Status | Result or Exact Error |",
            "|---|---|---|",
        ]
        for r in self.records:
            safe_result = r.result.replace("\n", " ").replace("|", "\\|")[:220]
            lines.append(f"| `{r.tool_name}` ({r.test_id}) | {r.status} | {safe_result} |")
        lines.append("")
        lines.append(
            f"Summary: PASS={counts['PASS']}, FAIL={counts['FAIL']}, "
            f"BLOCKED={counts['BLOCKED']}, UNTESTED={counts['UNTESTED']}, "
            f"NOT_APPLICABLE={counts['NOT_APPLICABLE']}, TOTAL={counts['TOTAL']}"
        )
        return "\n".join(lines)


def _git_status_short(cwd: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            return [line for line in proc.stdout.splitlines() if line.strip()]
    except Exception:
        pass
    return []


async def run_agent_self_test(workspace: Path | str | None = None) -> SelfTestReport:
    """Execute the safe, non-browser KRYTH agent self-test suite."""
    root = Path(workspace or Path.cwd()).resolve()
    temp_dir = (root / ".kryth" / "agent-test-temp").resolve()
    if not is_within(temp_dir, root):
        raise ValueError(f"Self-test directory escapes workspace root: {temp_dir}")

    report = SelfTestReport(
        workspace=str(root),
        temp_dir=str(temp_dir),
        git_status_before=_git_status_short(root),
    )

    cfg = Config(cwd=root)
    cfg.browser.enabled = False
    registry = create_default_registry(cfg)
    hooks = HookSystem(cfg)

    run_id = uuid.uuid4().hex[:8]
    memory_key = f"kryth_self_test_{run_id}"
    started_sessions: list[str] = []
    temp_created_by_us = not temp_dir.exists()

    async def _call(
        test_id: str,
        category: str,
        tool_name: str,
        params: dict[str, Any],
        *,
        expect_success: bool = True,
        verify_fn=None,
    ) -> Any:
        t0 = time.monotonic()
        res = await registry.invoke(tool_name, params, cwd=root, hook_system=hooks)
        dt = int(round((time.monotonic() - t0) * 1000))
        ok = (res.success == expect_success)
        detail = (res.output or res.error or "").strip().splitlines()
        summary = detail[0] if detail else ("ok" if ok else "failed")
        if ok and verify_fn is not None:
            v_ok, v_msg = verify_fn(res)
            ok = v_ok
            summary = v_msg
        elif not ok and res.error:
            summary = res.error.strip().splitlines()[0]
        report.records.append(
            SelfTestRecord(
                test_id=test_id,
                tool_name=tool_name,
                category=category,
                status="PASS" if ok else "FAIL",
                result=summary[:300],
                duration_ms=dt,
                exit_code=res.exit_code,
                error_category=(res.metadata or {}).get("error_category"),
            )
        )
        return res

    try:
        # 1. Initialize canonical temp workspace
        temp_dir.mkdir(parents=True, exist_ok=True)
        report.records.append(
            SelfTestRecord(
                test_id="fs-init",
                tool_name="workspace_init",
                category="filesystem",
                status="PASS" if temp_dir.is_dir() and is_within(temp_dir, root) else "FAIL",
                result=f"Verified temp dir inside workspace: {temp_dir}",
            )
        )

        # 2. Planning & Artifacts (read-only list so we don't mutate repo task checkpoint)
        await _call(
            "plan-list",
            "planning",
            "plan",
            {"action": "list"},
        )

        # 3. Memory CRUD with read-after-write and read-after-delete verification
        await _call("mem-list", "memory", "memory", {"action": "list"})
        await _call(
            "mem-set",
            "memory",
            "memory",
            {"action": "set", "key": memory_key, "value": f"val-{run_id}"},
            verify_fn=lambda r: (
                bool(r.verification.get("verified")),
                f"Verified write for key {memory_key}",
            ),
        )
        await _call(
            "mem-get",
            "memory",
            "memory",
            {"action": "get", "key": memory_key},
            verify_fn=lambda r: (
                f"val-{run_id}" in (r.output or ""),
                f"Exact value matched for key {memory_key}",
            ),
        )
        await _call(
            "mem-del",
            "memory",
            "memory",
            {"action": "delete", "key": memory_key},
            verify_fn=lambda r: (
                bool(r.verification.get("verified")),
                f"Verified delete for key {memory_key}",
            ),
        )
        await _call(
            "mem-absent",
            "memory",
            "memory",
            {"action": "get", "key": memory_key},
            verify_fn=lambda r: (
                (r.metadata or {}).get("found") is False,
                f"Confirmed key absent: {memory_key}",
            ),
        )

        # 4. Skills search & load
        search_res = await _call("skill-search", "skills", "skill_search", {"query": "bridge-protocol"})
        skills_found = (search_res.metadata or {}).get("skills") or []
        if skills_found:
            exact_name = skills_found[0].get("name", "")
            await _call(
                "skill-load",
                "skills",
                "skill_load",
                {"name": exact_name},
                verify_fn=lambda r: (bool((r.output or "").strip()), f"Loaded skill '{exact_name}'"),
            )
        else:
            report.records.append(
                SelfTestRecord(
                    test_id="skill-load",
                    tool_name="skill_load",
                    category="skills",
                    status="BLOCKED",
                    result="No matching skill returned by skill_search",
                )
            )

        # 5. Filesystem inside .kryth/agent-test-temp/
        sample_file = temp_dir / "sample.txt"
        rel_sample = ".kryth/agent-test-temp/sample.txt"
        rel_dir = ".kryth/agent-test-temp"
        await _call(
            "fs-write",
            "filesystem",
            "write",
            {"path": rel_sample, "content": "alpha\nbeta\ngamma\n"},
            verify_fn=lambda r: (
                sample_file.is_file() and "beta" in sample_file.read_text(encoding="utf-8"),
                "Wrote and verified sample.txt",
            ),
        )
        await _call(
            "fs-read",
            "filesystem",
            "read",
            {"path": rel_sample},
            verify_fn=lambda r: ("beta" in (r.output or ""), "Read sample.txt content"),
        )
        await _call(
            "fs-edit",
            "filesystem",
            "edit",
            {"path": rel_sample, "old_string": "beta", "new_string": "BETA_UPDATED"},
            verify_fn=lambda r: (
                "BETA_UPDATED" in sample_file.read_text(encoding="utf-8"),
                "Edited and verified sample.txt",
            ),
        )
        await _call("fs-listdir", "filesystem", "list_directories", {"path": rel_dir})
        await _call(
            "fs-glob",
            "filesystem",
            "glob",
            {"path": rel_dir, "pattern": "*.txt"},
            verify_fn=lambda r: ("sample.txt" in (r.output or ""), "Glob matched sample.txt"),
        )
        await _call(
            "fs-grep",
            "filesystem",
            "grep",
            {"path": rel_dir, "pattern": "BETA_UPDATED"},
            verify_fn=lambda r: ("BETA_UPDATED" in (r.output or ""), "Scoped grep matched BETA_UPDATED"),
        )

        # 6. Duplicate failed call prevention
        bad_path = ".kryth/agent-test-temp/does-not-exist-dir"
        r1 = await registry.invoke("list_directories", {"path": bad_path}, cwd=root, hook_system=hooks)
        r2 = await registry.invoke("list_directories", {"path": bad_path}, cwd=root, hook_system=hooks)
        dup_blocked = (not r1.success) and (not r2.success) and bool((r2.metadata or {}).get("retry_blocked"))
        report.records.append(
            SelfTestRecord(
                test_id="dup-prevent",
                tool_name="ToolRegistry.invoke",
                category="recovery",
                status="PASS" if dup_blocked else "FAIL",
                result=(
                    "Identical failed invocation blocked with RETRY_BLOCKED"
                    if dup_blocked
                    else f"Expected RETRY_BLOCKED, got metadata={r2.metadata}"
                ),
                error_category=(r2.metadata or {}).get("error_category"),
            )
        )

        # 7. Shell-aware detection
        ps_conflict = detect_command_shell_conflict("echo a && echo b", ShellType.POWERSHELL, "5.1.19041")
        report.records.append(
            SelfTestRecord(
                test_id="shell-detect",
                tool_name="detect_command_shell_conflict",
                category="terminal",
                status="PASS" if (ps_conflict and "SHELL_MISMATCH" in ps_conflict) else "FAIL",
                result=ps_conflict or "Failed to flag '&&' on PowerShell 5.1",
            )
        )

        # 8. Test runner framework detection (self-contained inside temp dir or repo)
        tr = TestRunnerTool(cfg)
        py_target = "tests/test_windows_path.py" if (root / "tests" / "test_windows_path.py").exists() else None
        ts_target = (
            "apps/desktop/src/services/browserLayout.test.ts"
            if (root / "apps" / "desktop" / "src" / "services" / "browserLayout.test.ts").exists()
            else None
        )
        if py_target is None:
            py_proj = temp_dir / "py_proj"
            py_proj.mkdir(parents=True, exist_ok=True)
            (py_proj / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
            (py_proj / "test_sample.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
            py_target = ".kryth/agent-test-temp/py_proj/test_sample.py"
        if ts_target is None:
            js_proj = temp_dir / "js_proj"
            js_proj.mkdir(parents=True, exist_ok=True)
            (js_proj / "package.json").write_text('{"devDependencies":{"vitest":"^1.0.0"}}', encoding="utf-8")
            (js_proj / "sample.test.ts").write_text("export {}\n", encoding="utf-8")
            ts_target = ".kryth/agent-test-temp/js_proj/sample.test.ts"
        py_eco, py_fw, _ = tr._detect(root, [py_target])
        ts_eco, ts_fw, _ = tr._detect(root, [ts_target])
        tr_ok = py_fw == "pytest" and ts_fw == "vitest"
        report.records.append(
            SelfTestRecord(
                test_id="test-runner-detect",
                tool_name="test_runner",
                category="terminal",
                status="PASS" if tr_ok else "FAIL",
                result=f"python={py_eco}/{py_fw}, desktop={ts_eco}/{ts_fw}",
            )
        )

        # 9. Terminal list
        await _call("term-list", "terminal", "terminal_list", {})

        # 10. MCP consistency (without launching external servers)
        report.records.append(
            SelfTestRecord(
                test_id="mcp-consistency",
                tool_name="mcp_search/mcp_activate",
                category="mcp",
                status="NOT APPLICABLE",
                result="MCPManager not attached in isolated self-test; covered by unit tests.",
            )
        )

        # 11. Browser explicitly excluded
        report.records.append(
            SelfTestRecord(
                test_id="browser-excluded",
                tool_name="browser",
                category="browser",
                status="NOT APPLICABLE",
                result="Explicitly excluded by task scope.",
            )
        )

        # 12. Subagents / external network require live LLM/network credentials
        report.records.append(
            SelfTestRecord(
                test_id="subagent-live",
                tool_name="subagent_codebase_investigator",
                category="orchestration",
                status="BLOCKED",
                result="Live LLM invocation not executed in offline self-test; lifecycle & aggregation covered by unit tests.",
            )
        )
        report.records.append(
            SelfTestRecord(
                test_id="network-live",
                tool_name="search/fetch",
                category="research",
                status="BLOCKED",
                result="Live external network calls not executed in offline self-test.",
            )
        )
    finally:
        # Guaranteed cleanup
        cleanup_info: dict[str, Any] = {}
        try:
            await registry.invoke("memory", {"action": "delete", "key": memory_key}, cwd=root, hook_system=hooks)
            verify_mem = await registry.invoke("memory", {"action": "get", "key": memory_key}, cwd=root, hook_system=hooks)
            cleanup_info["memory_key_removed"] = (verify_mem.metadata or {}).get("found") is False
        except Exception as exc:
            cleanup_info["memory_key_removed"] = False
            cleanup_info["memory_cleanup_error"] = str(exc)

        for sid in started_sessions:
            try:
                await registry.invoke("terminal_stop", {"session_id": sid}, cwd=root, hook_system=hooks)
            except Exception:
                pass
        cleanup_info["stopped_terminal_sessions"] = len(started_sessions)

        if temp_created_by_us and temp_dir.exists() and is_within(temp_dir, root):
            try:
                shutil.rmtree(temp_dir)
                cleanup_info["temp_dir_removed"] = not temp_dir.exists()
            except Exception as exc:
                cleanup_info["temp_dir_removed"] = False
                cleanup_info["temp_dir_error"] = str(exc)
        else:
            cleanup_info["temp_dir_removed"] = not temp_dir.exists()

        cleanup_info["mistyped_cryth_temp_exists"] = (root / ".cryth" / "agent-test-temp").exists()
        report.cleanup = cleanup_info
        report.git_status_after = _git_status_short(root)

    return report


def main() -> None:
    report = asyncio.run(run_agent_self_test())
    print(report.to_markdown())


if __name__ == "__main__":
    main()
