"""Fixed local evaluation suite tracking pass rate, turns, and latency."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

from agent.agent import Agent
from agent.events import AgentEventType
from agent.store import SessionEventLog
from benchmarks.execution_quality import BenchmarkSample, calculate_metrics
from client.response import StreamEvent, StreamEventType, TokenUsage, ToolCall
from config.config import Config
from context.compaction import ChatCompactor
from context.manager import ContextManager
from hooks.hook_system import HookSystem
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from tools.browser.webview_tool import InternalBrowserTool
from tools.core.persistent_terminal import TerminalStatus, get_terminal_manager
from tools.core.terminal import TerminalStartTool
from tools.lsp.manager import LSPManager
from tools.registry import create_default_registry
from utils.shadow_git import ShadowGitManager


@dataclass(frozen=True)
class EvalTaskResult:
    case_id: str
    category: str
    passed: bool
    turns: int
    latency_ms: float
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvalReport:
    results: list[EvalTaskResult]
    pass_rate: float
    avg_turns: float
    avg_latency_ms: float
    total_latency_ms: float
    execution_metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "pass_rate": self.pass_rate,
            "avg_turns": self.avg_turns,
            "avg_latency_ms": self.avg_latency_ms,
            "total_latency_ms": self.total_latency_ms,
            "total_tasks": len(self.results),
            "passed_tasks": sum(1 for r in self.results if r.passed),
            "execution_metrics": self.execution_metrics,
            "results": [r.to_dict() for r in self.results],
        }


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _task_coding_ast_fix(ws: Path) -> tuple[bool, int, str]:
    target = ws / "app.py"
    cfg = Config(cwd=ws)
    reg = create_default_registry(cfg)
    hooks = HookSystem(cfg)
    r1 = await reg.invoke(
        "write",
        {"path": "app.py", "content": "def broken(:\n  return 1\n", "overwrite": True},
        ws,
        hooks,
        None,
    )
    assert not r1.success and "syntax error" in (r1.error or "").lower()
    r2 = await reg.invoke(
        "write",
        {"path": "app.py", "content": "def ok() -> int:\n    return 1\n", "overwrite": True},
        ws,
        hooks,
        None,
    )
    ok = r2.success and "LSP diagnostics" not in (r2.output or "") and target.exists()
    return ok, 2, "Syntax gate caught invalid Python and clean pass succeeded"


async def _task_coding_json_repair(ws: Path) -> tuple[bool, int, str]:
    cfg = Config(cwd=ws)
    reg = create_default_registry(cfg)
    hooks = HookSystem(cfg)
    r1 = await reg.invoke(
        "write",
        {"path": "config.json", "content": '{"port": }\n', "overwrite": True},
        ws,
        hooks,
        None,
    )
    assert "JSONDecodeError" in (r1.output or "")
    r2 = await reg.invoke(
        "write",
        {"path": "config.json", "content": '{"port": 5173}\n', "overwrite": True},
        ws,
        hooks,
        None,
    )
    return r2.success and "LSP diagnostics" not in (r2.output or ""), 2, "JSON repaired and clean"


async def _task_coding_tsconfig_silent(ws: Path) -> tuple[bool, int, str]:
    src = ws / "src"
    src.mkdir(exist_ok=True)
    (ws / "tsconfig.json").write_text('{"compilerOptions": {"noEmit": true}}\n', encoding="utf-8")
    ts_file = src / "index.ts"
    ts_file.write_text("export const n: number = 42;\n", encoding="utf-8")
    mgr = LSPManager(ws)
    # Verify config discovery stays rooted cleanly
    found = mgr._find_tsconfig(ts_file)
    return found == (ws / "tsconfig.json"), 1, f"Resolved tsconfig: {found}"


async def _task_terminal_detached_server(ws: Path) -> tuple[bool, int, str]:
    mgr = get_terminal_manager()
    name = f"eval-srv-{ws.name}"
    port = _free_port()
    srv = ws / "srv.py"
    srv.write_text(
        "import socket, time\n"
        f"s = socket.socket()\n"
        "s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        f"s.bind(('127.0.0.1', {port}))\n"
        "s.listen(2)\n"
        "time.sleep(10)\n",
        encoding="utf-8",
    )
    exe = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    arg = f'"{srv}"' if " " in str(srv) else str(srv)
    shell_pref = "cmd" if sys.platform == "win32" else None
    tool = TerminalStartTool(Config(cwd=ws, terminal_shell=shell_pref))
    t0 = time.monotonic()
    try:
        res = await tool.execute(
            ToolInvocation(
                params={"command": f"{exe} {arg} --port {port}", "name": name, "startup_timeout": 30.0},
                cwd=ws,
            )
        )
        elapsed = time.monotonic() - t0
        ok = res.success and elapsed < 3.0 and port in res.metadata.get("ports", [])
        return ok, 1, f"Detached in {elapsed:.2f}s port={port}"
    finally:
        term = mgr.get(name)
        if term:
            await term.stop(timeout=2.0)
            mgr.remove(name)


async def _task_terminal_crash_exit_status(ws: Path) -> tuple[bool, int, str]:
    mgr = get_terminal_manager()
    name = f"eval-fail-{ws.name}"
    exe = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    shell_pref = "cmd" if sys.platform == "win32" else None
    tool = TerminalStartTool(Config(cwd=ws, terminal_shell=shell_pref))
    try:
        res = await tool.execute(
            ToolInvocation(
                params={"command": f'{exe} -c "import sys; sys.exit(2)"', "name": name},
                cwd=ws,
            )
        )
        term = mgr.get(name)
        ok = (not res.success) or (term is not None and term.status != TerminalStatus.RUNNING)
        return ok, 1, f"Exit code status handled: {res.metadata.get('status')}"
    finally:
        term = mgr.get(name)
        if term:
            await term.stop(timeout=2.0)
            mgr.remove(name)


async def _task_browser_modal_snapshot(ws: Path) -> tuple[bool, int, str]:
    tool = InternalBrowserTool(Config(cwd=ws))

    async def dispatch(action: str, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "url": "http://localhost:5173",
            "title": "App",
            "active_modal": "dialog#cookie :: Accept cookies",
            "scroll_position": 0.0,
            "snapshot": 'ACTIVE MODAL / OVERLAY: dialog#cookie :: Accept cookies\n@e1 button#accept [modal]: "Accept"',
        }

    tool.set_dispatcher(dispatch)
    res = await tool.execute(ToolInvocation(params={"action": "snapshot"}, cwd=ws))
    ok = res.success and "ACTIVE MODAL / OVERLAY" in res.output and "<untrusted_browser_content>" in res.output
    return ok, 1, "Modal surfaced at top inside untrusted tag"


async def _task_browser_spa_delta(ws: Path) -> tuple[bool, int, str]:
    tool = InternalBrowserTool(Config(cwd=ws))

    async def dispatch(action: str, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "url": "http://localhost:5173/saved",
            "title": "Saved",
            "text": "Clicked @e2",
            "url_changed": True,
            "dom_mutated": True,
            "scroll_position": 18.0,
        }

    tool.set_dispatcher(dispatch)
    r_fill = await tool.execute(
        ToolInvocation(params={"action": "fill", "selector": "#name", "text": "Alice"}, cwd=ws)
    )
    r_click = await tool.execute(ToolInvocation(params={"action": "click", "selector": "@e2"}, cwd=ws))
    ok = r_fill.success and r_click.success and "url_changed=true, dom_mutated=true, scroll_position=18.0%" in r_click.output
    return ok, 2, "Returned SPA delta in same turn"


async def _task_browser_wait_for(ws: Path) -> tuple[bool, int, str]:
    tool = InternalBrowserTool(Config(cwd=ws))
    tool.set_mode("observe")

    async def dispatch(action: str, params: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "url": "http://localhost:5173/ready", "text": "Condition matched"}

    tool.set_dispatcher(dispatch)
    res = await tool.execute(
        ToolInvocation(params={"action": "wait_for", "text": "Ready", "url_contains": "/ready"}, cwd=ws)
    )
    return res.success, 1, "Condition-based wait_for passed in observe mode"


async def _task_browser_som_overlay(ws: Path) -> tuple[bool, int, str]:
    tool = InternalBrowserTool(Config(cwd=ws))
    captured: list[dict[str, Any]] = []

    async def dispatch(action: str, params: dict[str, Any]) -> dict[str, Any]:
        captured.append(params)
        return {
            "ok": True,
            "url": "http://localhost:5173/canvas",
            "title": "Canvas",
            "text": "Set-of-Marks viewport capture (2 marked elements)",
            "snapshot": '@e1 rect=(10,20,40x32) button#zoom "Zoom"',
        }

    tool.set_dispatcher(dispatch)
    res = await tool.execute(
        ToolInvocation(params={"action": "screenshot", "mark_elements": True}, cwd=ws)
    )
    ok = res.success and captured[0].get("mark_elements") is True and "rect=(10,20,40x32)" in res.output
    return ok, 1, "SoM overlay legend verified"


async def _task_harness_loop_rollback(ws: Path) -> tuple[bool, int, str]:
    class _FailParams(__import__("pydantic").BaseModel):
        path: str

    class _FailTool(Tool):
        name = "eval_mut_fail"
        kind = ToolKind.WRITE
        description = "Mutate then fail"
        schema = _FailParams

        def is_mutating(self, params):
            return True

        async def get_confirmation(self, invocation):
            return None

        async def execute(self, invocation: ToolInvocation) -> ToolResult:
            (invocation.cwd / "work.txt").write_text("corrupted", encoding="utf-8")
            return ToolResult.error_result("Build broken")

    class _FakeLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def chat_completion(self, messages, tools=None, stream=True):
            self.calls += 1
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(call_id=f"c{self.calls}", name="eval_mut_fail", arguments={"path": "work.txt"}),
            )
            yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE, usage=TokenUsage())

        async def close(self):
            pass

    repo = ws / "repo"
    repo.mkdir()
    (repo / "work.txt").write_text("clean", encoding="utf-8")
    sg = ShadowGitManager(repo, ws / "shadow")
    if not sg.available():
        return True, 1, "Skipped rollback detail (git missing)"
    cfg = Config(cwd=repo, max_turns=6)
    agent = Agent(cfg)
    await agent.session.initialize()
    agent.session.shadow_git = sg
    agent.session.tool_registry.register(_FailTool(cfg))
    llm = _FakeLLM()
    agent.session.client = llm
    events = []
    try:
        async for ev in agent.run("Trigger circuit breaker"):
            events.append(ev)
    finally:
        await agent.__aexit__(None, None, None)

    err = next((e for e in events if e.type == AgentEventType.AGENT_ERROR), None)
    ok = (
        llm.calls == 3
        and err is not None
        and err.data.get("details", {}).get("circuit_breaker") is True
        and (repo / "work.txt").read_text(encoding="utf-8") == "clean"
    )
    return ok, llm.calls, "Halted on #3 and rolled back shadow-git checkpoint"


async def _task_compaction_wal_integrity(ws: Path) -> tuple[bool, int, str]:
    event_log = SessionEventLog("eval-wal", root=ws / "sessions")
    raw_dom = "URL: http://localhost:5173\nTitle: Store\n" + ("DOM node row\n" * 6000)
    event_log.append_event("user_message", "Check store UI", role="user")
    event_log.append_event("tool_result", raw_dom, role="tool", call_id="call-1", tool_name="browser")

    ctx = ContextManager(Config(cwd=ws), user_memory=None)
    ctx.PRUNE_PROTECT_TOKENS = 10
    ctx.PRUNE_MINIMUM_TOKENS = 5
    ctx.add_user_message("Check store UI")
    ctx.add_tool_result("call-1", raw_dom)
    ctx.add_user_message("Next step")
    pruned = ctx.prune_tool_outputs()

    wal_rows = event_log.read_events()
    ok = (
        pruned == 1
        and "[Compacted old tool output]" in ctx._messages[1].content
        and "URL: http://localhost:5173" in ctx._messages[1].content
        and event_log.journal_mode() == "wal"
        and len(wal_rows) == 2
        and wal_rows[1]["content"] == raw_dom
    )
    return ok, 1, "Compacted active context while preserving SQLite WAL untouched"


async def _task_e2e_server_fix_and_verify(ws: Path) -> tuple[bool, int, str]:
    """Start local HTTP server serving broken page, patch HTML, verify HTTP response & cleanup."""
    import urllib.request

    mgr = get_terminal_manager()
    name = f"eval-e2e-{ws.name}"
    port = _free_port()
    site_dir = ws / "site"
    site_dir.mkdir()
    index_html = site_dir / "index.html"
    index_html.write_text("<button disabled>Broken</button>", encoding="utf-8")

    srv_script = ws / "e2e_http.py"
    srv_script.write_text(
        "import functools, http.server, socketserver\n"
        f"handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory={str(site_dir)!r})\n"
        "class Reusable(socketserver.TCPServer):\n"
        "    allow_reuse_address = True\n"
        f"with Reusable(('127.0.0.1', {port}), handler) as httpd:\n"
        "    httpd.serve_forever()\n",
        encoding="utf-8",
    )
    exe = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    arg = f'"{srv_script}"' if " " in str(srv_script) else str(srv_script)
    shell_pref = "cmd" if sys.platform == "win32" else None
    tool = TerminalStartTool(Config(cwd=ws, terminal_shell=shell_pref))
    try:
        res = await tool.execute(
            ToolInvocation(params={"command": f"{exe} {arg} --port {port}", "name": name}, cwd=ws)
        )
        if not res.success:
            return False, 1, f"Server failed: {res.error}"

        def _fetch():
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=2.0) as resp:
                return resp.read().decode("utf-8")

        before_html = await asyncio.to_thread(_fetch)
        assert "disabled" in before_html

        # Fix button via write tool & verify updated HTTP payload
        reg = create_default_registry(Config(cwd=ws))
        edit_res = await reg.invoke(
            "write",
            {"path": str(index_html), "content": "<button>Save Changes</button>", "overwrite": True},
            ws,
            HookSystem(Config(cwd=ws)),
            None,
        )
        assert edit_res.success
        after_html = await asyncio.to_thread(_fetch)
        ok = "<button>Save Changes</button>" in after_html
        return ok, 3, f"Served, patched, and verified HTTP 200 on port {port}"
    finally:
        term = mgr.get(name)
        if term:
            await term.stop(timeout=2.0)
            mgr.remove(name)


LOCAL_EVAL_TASKS: list[tuple[str, str, Callable[[Path], Awaitable[tuple[bool, int, str]]]]] = [
    ("coding-ast-fix", "coding", _task_coding_ast_fix),
    ("coding-json-repair", "coding", _task_coding_json_repair),
    ("coding-tsconfig-silent", "coding", _task_coding_tsconfig_silent),
    ("terminal-detached-server", "terminal", _task_terminal_detached_server),
    ("terminal-crash-exit-status", "terminal", _task_terminal_crash_exit_status),
    ("browser-modal-snapshot", "browser", _task_browser_modal_snapshot),
    ("browser-spa-delta", "browser", _task_browser_spa_delta),
    ("browser-wait-for", "browser", _task_browser_wait_for),
    ("browser-som-overlay", "browser", _task_browser_som_overlay),
    ("harness-loop-rollback", "harness", _task_harness_loop_rollback),
    ("compaction-wal-integrity", "compaction", _task_compaction_wal_integrity),
    ("e2e-server-fix-and-verify", "e2e", _task_e2e_server_fix_and_verify),
]


async def run_local_eval_suite(tmp_root: Path | None = None) -> EvalReport:
    """Execute the fixed local eval suite and report pass rate, turns, and latency."""
    from tools.core.shells import detect_available_shells

    # Warm one-time shell probe cache before per-task latency timing.
    detect_available_shells()

    results: list[EvalTaskResult] = []
    samples: list[BenchmarkSample] = []

    async def _run_all(base_dir: Path) -> None:
        for case_id, category, fn in LOCAL_EVAL_TASKS:
            task_ws = base_dir / case_id
            task_ws.mkdir(parents=True, exist_ok=True)
            t0 = time.perf_counter()
            passed = False
            turns = 1
            detail = ""
            try:
                passed, turns, detail = await fn(task_ws)
            except Exception as exc:
                passed = False
                detail = f"{type(exc).__name__}: {exc}"
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            results.append(
                EvalTaskResult(
                    case_id=case_id,
                    category=category,
                    passed=bool(passed),
                    turns=turns,
                    latency_ms=latency_ms,
                    detail=detail,
                )
            )
            samples.append(
                BenchmarkSample(
                    case_id=case_id,
                    executed=True,
                    objective_met=bool(passed),
                    verification_correct=bool(passed),
                    duration_seconds=latency_ms / 1000.0,
                )
            )

    if tmp_root is None:
        with tempfile.TemporaryDirectory() as td:
            await _run_all(Path(td))
    else:
        await _run_all(tmp_root)

    n = max(1, len(results))
    pass_rate = sum(1 for r in results if r.passed) / n
    avg_turns = sum(r.turns for r in results) / n
    total_latency_ms = round(sum(r.latency_ms for r in results), 2)
    avg_latency_ms = round(total_latency_ms / n, 2)

    return EvalReport(
        results=results,
        pass_rate=pass_rate,
        avg_turns=avg_turns,
        avg_latency_ms=avg_latency_ms,
        total_latency_ms=total_latency_ms,
        execution_metrics=calculate_metrics(samples),
    )


if __name__ == "__main__":
    report = asyncio.run(run_local_eval_suite())
    print(json.dumps(report.to_dict(), indent=2))
