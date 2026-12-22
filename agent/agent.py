from __future__ import annotations
import asyncio
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any, AsyncGenerator, Awaitable, Callable
from agent.session import Session
from agent.store import SessionRecord
from config.config import Config
from agent.events import AgentEvent, AgentEventType
from client.response import StreamEventType, TokenUsage, ToolCall, ToolResultMessage
from agent.harness.environment import ensure_project_environment
from agent.harness.loop_guard import ActionLoopGuard, reflection_prompt
from agent.harness.tool_arguments import parse_error_from
from agent.harness.verification import GateResult, PostWriteVerifier, TurnCompletionGate
from context.compaction import build_compaction_task_snapshot
from prompts import create_loop_breaker_prompt
from tools.base import (
    ContextBudgetExceeded,
    ExecutionStatus,
    InterruptionType,
    ToolConfirmation,
    ToolResult,
)
from utils.development_supervisor import (
    TASK_RUNNING, TASK_COMPLETED_STATE, TASK_PENDING, TASK_FAILED,
    TASK_BLOCKED, TASK_AWAITING_APPROVAL, TASK_VERIFICATION_REQUIRED,
    TASK_VERIFIED,
)
from utils.execution_record import ExecutionRecorder
from utils.paths import display_path_relative_to_cwd
from utils.text import estimate_request_tokens

logger = logging.getLogger(__name__)


class _ThoughtTagStreamParser:
    """Incrementally split `<thought>...</thought>` blocks from streamed text deltas."""

    _OPEN = "<thought>"
    _CLOSE = "</thought>"

    def __init__(self) -> None:
        self.in_thought = False
        self._buf = ""

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        if not chunk:
            return []
        self._buf += chunk
        out: list[tuple[str, str]] = []
        while self._buf:
            tag = self._CLOSE if self.in_thought else self._OPEN
            kind = "thought" if self.in_thought else "text"
            lower = self._buf.lower()
            idx = lower.find(tag)
            if idx != -1:
                if idx > 0:
                    out.append((kind, self._buf[:idx]))
                self._buf = self._buf[idx + len(tag):]
                self.in_thought = not self.in_thought
                continue
            keep = 0
            max_check = min(len(self._buf), len(tag) - 1)
            for k in range(max_check, 0, -1):
                if tag.startswith(lower[-k:]):
                    keep = k
                    break
            emit_len = len(self._buf) - keep
            if emit_len > 0:
                out.append((kind, self._buf[:emit_len]))
                self._buf = self._buf[emit_len:]
            break
        return out

    def flush(self) -> list[tuple[str, str]]:
        if not self._buf:
            return []
        kind = "thought" if self.in_thought else "text"
        piece = self._buf
        self._buf = ""
        return [(kind, piece)]


_PREAMBLE_LEAD_IN_RE = re.compile(
    r"^(?:here(?:'s| is)\s+the\s+todo\b|let me\b|now\s+(?:let me|i(?:'ll| will)|creating|updating|running|checking|installing|writing|reading|editing|searching|building|testing)\b|i(?:'ll| will)\b|next,\s*(?:let me|i(?:'ll| will))\b|first,\s*let me\b)",
    re.IGNORECASE,
)


def is_trivial_tool_preamble(text: str) -> bool:
    """Return True for play-by-play tool lead-ins or echoed todo lists that should not split cycles."""
    stripped = (text or "").strip()
    if not stripped:
        return True
    if stripped.endswith(":") and len(stripped) <= 320:
        return True
    lower = stripped.lower()
    if lower.startswith("here's the todo") or lower.startswith("here is the todo") or "**todo" in lower[:160]:
        return True
    if len(stripped) <= 180 and _PREAMBLE_LEAD_IN_RE.match(stripped):
        return True
    return False


def _rel_display_path(raw: str, cwd: Path | str | None) -> str:
    if not raw:
        return ""
    if cwd:
        try:
            return str(display_path_relative_to_cwd(raw, Path(cwd))).replace("\\", "/")
        except Exception:
            pass
    return raw.replace("\\", "/")


def _file_ext(path: str | None) -> str | None:
    if not path:
        return None
    name = path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "." not in name:
        return None
    ext = name.rsplit(".", 1)[-1].lower()
    return ext or None


def _compute_line_range(args: dict[str, Any], meta: dict[str, Any]) -> str | None:
    start_line = args.get("start_line") or args.get("startLine") or args.get("line")
    end_line = args.get("end_line") or args.get("endLine")
    if isinstance(start_line, int) and start_line >= 1:
        if isinstance(end_line, int) and end_line > start_line:
            return f"#L{start_line}-{end_line}"
        return f"#L{start_line}"

    offset = args.get("offset")
    limit = args.get("limit")
    total_lines = meta.get("total_lines") or meta.get("lines")

    has_offset = isinstance(offset, int) and offset >= 1
    has_limit = isinstance(limit, int) and limit >= 1
    has_total = isinstance(total_lines, int) and total_lines >= 1

    if has_offset or has_limit:
        start = offset if has_offset else 1
        if has_limit:
            end = start + limit - 1
            if has_total:
                end = min(end, total_lines)
            return f"#L{start}-{end}" if end > start else f"#L{start}"
        if has_total and total_lines >= start:
            return f"#L{start}-{total_lines}" if total_lines > start else f"#L{start}"
        return f"#L{start}"

    if has_total:
        return f"#L1-{total_lines}" if total_lines > 1 else "#L1"
    return None


def _extract_patch_paths(patch_text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for line in patch_text.splitlines():
        m = re.match(r"^\*\*\*\s*(Create|Update|Delete|Rename)\s+File:\s*(.+)$", line.strip(), re.I)
        if not m:
            continue
        op = m.group(1).lower()
        target = m.group(2).strip()
        if op == "rename" and "->" in target:
            target = target.split("->", 1)[1].strip()
        out.append((op, target))
    return out


def humanize_tool_activity(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    phase: str = "start",
    result: dict[str, Any] | None = None,
    cwd: Path | str | None = None,
) -> dict[str, Any]:
    """Map raw tool invocations to Antigravity-style human-readable activity metadata."""
    args = dict(arguments or {})
    res = dict(result or {})
    meta = res.get("metadata") if isinstance(res.get("metadata"), dict) else {}
    lower = (name or "unknown").lower()

    action_verb = "Ran"
    label = ""
    file_path: str | None = None
    file_name: str | None = None
    file_ext: str | None = None
    line_range: str | None = None
    cycle_title = "Working on task"

    if lower in {"read", "read_file"}:
        raw_path = str(meta.get("path") or args.get("path") or args.get("file_path") or "")
        rel = _rel_display_path(raw_path, cwd)
        file_path = rel or None
        file_name = rel.rsplit("/", 1)[-1] if rel else None
        file_ext = _file_ext(file_name)
        line_range = _compute_line_range(args, meta)
        action_verb = "Analyzed"
        label = f"Analyzed {rel}" if rel else "Analyzed file"
        cycle_title = "Exploring repository layout and architecture"

    elif lower in {"edit", "edit_file"}:
        raw_path = str(meta.get("path") or args.get("path") or args.get("file_path") or "")
        rel = _rel_display_path(raw_path, cwd)
        file_path = rel or None
        file_name = rel.rsplit("/", 1)[-1] if rel else None
        file_ext = _file_ext(file_name)
        line_range = _compute_line_range(args, meta)
        action_verb = "Updated"
        label = f"Updated {rel}" if rel else "Updated file"
        cycle_title = "Implementing changes"

    elif lower in {"write", "write_file"}:
        raw_path = str(meta.get("path") or args.get("path") or args.get("file_path") or "")
        rel = _rel_display_path(raw_path, cwd)
        file_path = rel or None
        file_name = rel.rsplit("/", 1)[-1] if rel else None
        file_ext = _file_ext(file_name)
        err_lower = str(res.get("error") or "").lower()
        if phase == "complete" and (meta.get("overwrite_required") or "already exists" in err_lower):
            action_verb = "Skipped"
            label = f"Skipped existing {rel}" if rel else "Skipped existing file"
        else:
            is_new = meta.get("is_new_file")
            if is_new is None:
                is_new = not bool(args.get("overwrite", False))
            action_verb = "Created" if is_new else "Updated"
            label = f"{action_verb} {rel}" if rel else f"{action_verb} file"
        cycle_title = "Implementing changes"

    elif lower == "apply_patch":
        file_diffs = meta.get("file_diffs")
        parsed_ops = _extract_patch_paths(str(args.get("patch") or ""))
        if isinstance(file_diffs, list) and len(file_diffs) == 1 and isinstance(file_diffs[0], dict):
            rel = _rel_display_path(str(file_diffs[0].get("path") or ""), cwd)
            is_new = bool(file_diffs[0].get("is_new_file", False))
            file_path = rel or None
            file_name = rel.rsplit("/", 1)[-1] if rel else None
            file_ext = _file_ext(file_name)
            action_verb = "Created" if is_new else "Updated"
            label = f"{action_verb} {rel}" if rel else "Applied patch"
        elif isinstance(file_diffs, list) and len(file_diffs) > 1:
            action_verb = "Updated"
            label = f"Updated {len(file_diffs)} files"
        elif len(parsed_ops) == 1:
            op, target = parsed_ops[0]
            rel = _rel_display_path(target, cwd)
            file_path = rel or None
            file_name = rel.rsplit("/", 1)[-1] if rel else None
            file_ext = _file_ext(file_name)
            action_verb = "Created" if op == "create" else "Updated"
            label = f"{action_verb} {rel}" if rel else "Applied patch"
        elif len(parsed_ops) > 1:
            action_verb = "Updated"
            label = f"Updated {len(parsed_ops)} files"
        else:
            raw_path = str(meta.get("path") or "")
            rel = _rel_display_path(raw_path, cwd)
            file_path = rel or None
            file_name = rel.rsplit("/", 1)[-1] if rel else None
            file_ext = _file_ext(file_name)
            action_verb = "Updated"
            label = f"Updated {rel}" if rel else "Updated workspace files"
        cycle_title = "Implementing changes"

    elif lower == "grep":
        raw_path = str(args.get("path") or ".").strip()
        rel = _rel_display_path(raw_path, cwd)
        action_verb = "Searched"
        if not raw_path or raw_path == "." or rel == ".":
            label = "Searched codebase"
        else:
            label = f"Searched {rel}"
            if "." in rel.rsplit("/", 1)[-1]:
                file_path = rel
                file_name = rel.rsplit("/", 1)[-1]
                file_ext = _file_ext(file_name)
        cycle_title = "Exploring repository layout and architecture"

    elif lower == "glob":
        pattern = str(args.get("pattern") or "").strip()
        action_verb = "Searched"
        label = f"Searched files matching {pattern}" if pattern else "Searched workspace files"
        cycle_title = "Exploring repository layout and architecture"

    elif lower in {"list_directories", "list_dir", "list_directory"}:
        raw_path = str(args.get("path") or ".").strip()
        rel = _rel_display_path(raw_path, cwd).replace("\\", "/")
        action_verb = "Analyzed"
        if not raw_path or raw_path == "." or rel == "." or rel == "./":
            label = "Listed workspace directory"
        else:
            subdir = rel.lstrip("./").rstrip("/") + "/"
            label = f"Listed {subdir}"
        file_path = None
        file_name = None
        cycle_title = "Exploring repository layout and architecture"

    elif lower == "bash":
        cmd = " ".join(str(args.get("command") or "").strip().split())
        cmd_lower = cmd.lower()
        action_verb = "Ran"
        if "pytest" in cmd_lower:
            label = "Run Python pytest verification suite"
            cycle_title = "Running verification suite"
        elif "vitest" in cmd_lower or "npm test" in cmd_lower:
            label = "Run frontend Vitest suite"
            cycle_title = "Running verification suite"
        elif "tsc" in cmd_lower or "type-check" in cmd_lower:
            label = "Run TypeScript type check"
            cycle_title = "Running verification suite"
        elif "cargo test" in cmd_lower:
            label = "Run Rust Cargo test suite"
            cycle_title = "Running verification suite"
        elif "cargo check" in cmd_lower or "clippy" in cmd_lower:
            label = "Run Rust workspace check"
            cycle_title = "Running verification suite"
        elif "vite build" in cmd_lower or "npm run build" in cmd_lower:
            label = "Run project build"
            cycle_title = "Running verification checks"
        elif "ruff" in cmd_lower or "mypy" in cmd_lower:
            label = "Run static analysis check"
            cycle_title = "Running verification suite"
        elif cmd_lower.startswith("git ") or " git " in cmd_lower:
            label = "Inspect git repository state"
            cycle_title = "Exploring repository layout and architecture"
        else:
            short = cmd[:52] + ("..." if len(cmd) > 52 else "")
            label = f"Run {short}" if short else "Run shell command"
            cycle_title = "Running terminal commands"

    elif lower == "terminal_start":
        t_name = str(args.get("name") or "").strip()
        action_verb = "Ran"
        label = f"Started background process ({t_name})" if t_name else "Started background process"
        cycle_title = "Managing background processes"

    elif lower in {"terminal_status", "terminal_list"}:
        action_verb = "Analyzed"
        label = "Listed background processes" if lower == "terminal_list" else "Checked background process status"
        cycle_title = "Checking background processes"

    elif lower in {"terminal_logs", "terminal_output"}:
        action_verb = "Analyzed"
        label = "Read background process logs"
        cycle_title = "Checking background processes"

    elif lower == "terminal_input":
        action_verb = "Ran"
        label = "Sent input to background process"
        cycle_title = "Managing background processes"

    elif lower == "terminal_stop":
        action_verb = "Ran"
        label = "Terminated background process"
        cycle_title = "Cleaning up background processes"

    elif lower == "terminal_restart":
        action_verb = "Ran"
        label = "Restarted background process"
        cycle_title = "Managing background processes"

    elif lower == "update_artifact":
        art_type = str(args.get("artifact_type") or meta.get("artifact_type") or "artifact")
        filename = {
            "task": "task.md",
            "implementation_plan": "implementation_plan.md",
            "walkthrough": "walkthrough.md",
        }.get(art_type, f"{art_type}.md")
        rel = str(meta.get("relative_path") or filename)
        file_path = rel
        file_name = filename
        file_ext = "md"
        action_verb = "Updated"
        label = f"Updated {filename}"
        cycle_title = {
            "task": "Updating task checklist",
            "implementation_plan": "Drafting implementation plan",
            "walkthrough": "Writing walkthrough summary",
        }.get(art_type, "Updating session artifacts")

    elif lower == "ask_user":
        action_verb = "Asked"
        label = "Asked you a clarifying question"
        cycle_title = "Waiting for your input"

    elif lower == "request_plan_review":
        action_verb = "Analyzed"
        label = "Prepared implementation plan for review"
        cycle_title = "Awaiting plan review"

    elif lower == "plan":
        action_verb = "Updated"
        label = "Updated task checklist"
        cycle_title = "Updating task checklist"

    elif lower == "search":
        query = str(args.get("query") or "").strip()
        short_q = query[:48] + ("..." if len(query) > 48 else "")
        action_verb = "Searched"
        label = f"Searched web for {short_q}" if short_q else "Searched web"
        cycle_title = "Researching documentation"

    elif lower == "fetch":
        url = str(args.get("url") or "").strip()
        short_u = url[:52] + ("..." if len(url) > 52 else "")
        action_verb = "Analyzed"
        label = f"Fetched {short_u}" if short_u else "Fetched web page"
        cycle_title = "Researching documentation"

    elif lower == "browser":
        act = str(args.get("action") or "navigate").lower()
        action_verb = "Analyzed" if act in {"snapshot", "get_text", "screenshot", "inspect"} else "Ran"
        label = {
            "navigate": "Navigated browser preview",
            "open": "Opened URL in browser preview",
            "click": "Clicked element in browser preview",
            "type": "Entered text in browser preview",
            "snapshot": "Inspected browser page DOM",
            "screenshot": "Captured browser screenshot",
        }.get(act, f"Browser {act.replace('_', ' ')}")
        cycle_title = "Verifying in browser preview"

    elif lower == "memory":
        action_verb = "Updated"
        label = "Updated workspace memory"
        cycle_title = "Updating workspace memory"

    elif lower in {"mcp_search", "skill_search"}:
        action_verb = "Searched"
        label = "Searched available MCP tools" if lower == "mcp_search" else "Searched available agent skills"
        cycle_title = "Discovering capabilities"

    elif lower == "mcp_activate":
        srv = str(args.get("server") or "").strip()
        action_verb = "Ran"
        label = f"Activated {srv} tools" if srv else "Activated MCP tools"
        cycle_title = "Connecting tools"

    elif lower == "skill_load":
        sk = str(args.get("name") or "").strip()
        action_verb = "Analyzed"
        label = f"Loaded {sk} skill guide" if sk else "Loaded skill guide"
        cycle_title = "Reading skill instructions"

    else:
        human_name = lower.replace("__", " ").replace("_", " ").strip()
        action_verb = "Ran"
        label = f"Ran {human_name}" if human_name else "Ran background step"
        cycle_title = "Executing task step"

    exit_code = res.get("exit_code")
    if exit_code is None:
        exit_code = meta.get("exit_code")
    duration_ms = res.get("duration_ms")
    stdout = res.get("output") if phase == "complete" else None
    stderr = res.get("error") if phase == "complete" else None

    details: dict[str, Any] = {
        "tool_name": name,
        "arguments": args,
    }
    if duration_ms is not None:
        details["duration_ms"] = duration_ms
    if exit_code is not None:
        details["exit_code"] = exit_code
    if stdout:
        details["stdout"] = stdout
    if stderr:
        details["stderr"] = stderr

    return {
        "label": label,
        "actionVerb": action_verb,
        "filePath": file_path,
        "fileName": file_name,
        "fileExt": file_ext,
        "lineRange": line_range,
        "cycleTitle": cycle_title,
        "details": details,
    }


def should_retry_tool_result(tool: Any, params: dict[str, Any], result: Any) -> bool:
    """Whether an automatically retried tool call is safe and worthwhile.

    Only read-only tools that failed for a transient reason are retried. A
    mutating tool may have produced a partial side effect, so the model must
    inspect it before deciding to try again.
    """
    if result is None or getattr(result, "success", False):
        return False
    metadata = getattr(result, "metadata", {}) or {}
    if metadata.get("recovery_stop"):
        return False
    if str(metadata.get("error_category") or "") not in {"network", "timeout", "TIMEOUT"}:
        return False
    if not bool(metadata.get("error_retryable", True)):
        return False
    if tool is None:
        return False
    try:
        return not tool.is_mutating(params or {})
    except Exception:
        return False


_NEW_PROJECT_INTENT_RE = re.compile(
    r"\b(?:create|build|scaffold|init(?:ialize)?|bootstrap|generate|make|setup|set up|start|write)\b"
    r".{0,40}\b(?:project|app(?:lication)?|website|site|web|api|server|backend|frontend|cli|script|repo(?:sitory)?|package|module|file|game|page|component|tool|code)\b"
)
_FILE_CREATION_RE = re.compile(
    r"\b(?:create|write|make|init(?:ialize)?)\s+(?:a\s+|an\s+|the\s+)?[a-z0-9_.-]+\.[a-z0-9]{1,8}\b"
)

# A request for a skeleton legitimately contains TODO markers.
_SKELETON_INTENT_RE = re.compile(
    r"\b(skeleton|scaffold|placeholder|stub(?:s|bed)?|boilerplate|outline only|wireframe)\b",
    re.IGNORECASE,
)


def _confirms_new_project(message: str) -> bool:
    """Recognize an explicit confirmation or creation intent in a blank workspace."""
    raw_lower = message.lower().strip()
    normalized = re.sub(r"[^a-z0-9]+", " ", raw_lower).strip()
    if normalized in {
        "yes", "yes please", "yes start here", "here", "go ahead",
        "proceed", "continue", "confirm", "start here", "new project",
        "new project here", "start a new project here", "start new project here",
        "start a new project", "start new project", "create a new project here",
        "create new project here",
    }:
        return True
    if normalized.startswith("yes "):
        return True
    return bool(_NEW_PROJECT_INTENT_RE.search(normalized) or _FILE_CREATION_RE.search(raw_lower))


class Agent:
    def __init__(
        self,
        config: Config,
        confirmation_callback: Callable[[ToolConfirmation], Awaitable[bool]] | None = None,
        resume: str | None = None,
        progress_callback: Callable[[str], None] | None = None,
        user_input_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        mcp_auth_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        mcp_status_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        plan_review_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        is_subagent: bool = False,
    ):
        self.config = config
        self._is_subagent = bool(is_subagent)
        self.session: Session | None = Session(self.config)
        if self._is_subagent:
            self.session.non_interactive = True
        self.session.approval_manager.confirmation_callback = confirmation_callback
        self.session.user_input_callback = user_input_callback
        self.session.mcp_auth_callback = mcp_auth_callback
        self.session.mcp_status_callback = mcp_status_callback
        self.session.plan_review_callback = plan_review_callback
        self.execution_recorder = ExecutionRecorder(config.cwd)
        try:
            from tools.core.failure_learning import FailureLearningStore

            self.failure_learning = FailureLearningStore(config.cwd)
        except Exception:
            self.failure_learning = None
        self._tool_started_at: dict[str, float] = {}
        self._turn_gate: TurnCompletionGate | None = None
        self._gate_failure: str | None = None
        self._loop_guard = ActionLoopGuard()
        self._allow_stubs = False

        self.progress_callback = progress_callback

        # Resolved on entry, once the session has a context manager to fill.
        self._resume = resume
        self.resumed: SessionRecord | None = None
        self.interruption_type: InterruptionType | None = None
        self.interruption_reason: str | None = None
        self.interruption_exception: BaseException | None = None
        self._loop_finished_cleanly: bool = False
        self._turn_baseline_commit: str | None = None
        self._budget_max_turns: int | None = None
        self._budget_max_tokens: int | None = None
        self._budget_turns_used: int = 0
        self._budget_tokens_used: int = 0
        self._budget_exhausted: bool = False

    @staticmethod
    def _humanize_tool_activity(
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        phase: str = "start",
        result: dict[str, Any] | None = None,
        cwd: Path | str | None = None,
    ) -> dict[str, Any]:
        """Return structured human-readable activity metadata for a tool invocation."""
        return humanize_tool_activity(
            name,
            arguments,
            phase=phase,
            result=result,
            cwd=cwd,
        )

    def _attribute_to_active_task(self, event: AgentEvent) -> AgentEvent:
        """Attach the active `task.md` step id to tool events.

        The frontend nests each tool trace under the checklist row that was
        `- [/]` while the tool ran, so the id is captured at *start* time and
        must travel with the completion event too.
        """
        if event.type not in {
            AgentEventType.TOOL_CALL_START,
            AgentEventType.TOOL_CALL_COMPLETE,
        }:
            return event
        session = self.session
        data = dict(event.data)
        call_id = data.get("call_id")
        # Capture the active task at start time and reuse it for the matching
        # completion event, because the checklist can advance in between.
        tool_task_ids = getattr(self, "_tool_task_ids", None)
        if tool_task_ids is None:
            tool_task_ids = {}
            self._tool_task_ids = tool_task_ids
        if event.type == AgentEventType.TOOL_CALL_START:
            task_id = getattr(session, "active_task_id", None) if session else None
            if not task_id:
                task_id = "default"
            if call_id is not None:
                tool_task_ids[call_id] = task_id
        else:
            task_id = tool_task_ids.pop(call_id, None) if call_id is not None else None
            if task_id is None:
                task_id = getattr(session, "active_task_id", None) if session else None
                if not task_id:
                    task_id = "default"
        # Pre-checklist exploration runs before task.md exists; keep those
        # traces in a dedicated "Exploration & Context" group rather than
        # dropping them.
        data.setdefault("task_id", task_id)
        return AgentEvent(type=event.type, data=data)

    async def run(self, message: str, images: list[dict[str, str]] | None = None):
        wait_for_warmup = getattr(self.session, "wait_for_warmup", None)
        if callable(wait_for_warmup):
            try:
                await wait_for_warmup()
            except Exception:
                pass
        await self.session.hook_system.trigger_before_agent(message)
        # A new user turn starts a fresh spiral window, and a request that asks
        # for a skeleton/placeholder exempts those markers from the stub check.
        guard = getattr(self, "_loop_guard", None)
        if guard is not None:
            guard.reset()
        self._allow_stubs = bool(_SKELETON_INTENT_RE.search(message or ""))
        initial_task = self.session.development_supervisor.state.get("task_checkpoint") or {}
        initial_task_id = initial_task.get("task_id")
        # An unfinished task is only picked up when this session allows task
        # resumption and its checkpoint is still running. Starting a new chat
        # disables resumption and clears the previous checkpoint so a stale
        # task cannot be adopted here — explicit resume re-enables it first.
        task_resume_enabled = getattr(self.session, "task_resume_enabled", True)
        resumed_incomplete_task = bool(
            task_resume_enabled and initial_task.get("status") == TASK_RUNNING
        )

        workspace_confirmed = bool(getattr(self.session, "workspace_confirmed", False))
        if (
            not workspace_confirmed
            and self.session.project_context
            and self.session.project_context.is_ambiguous
        ):
            if _confirms_new_project(message):
                self.session.workspace_confirmed = True
            else:
                hint = (
                    self.session.project_context_hint
                    or f"Workspace `{self.session.config.cwd}` appears to be empty or new."
                )
                question = (
                    "Did you mean to start a new project here, or point KRYTH at a "
                    "different directory?"
                )
                if (
                    getattr(self.session, "user_input_callback", None) is not None
                    and hasattr(self.session, "request_user_input")
                ):
                    prompt_text = hint if question in hint else f"{hint}\n\n{question}"
                    reply = await self.session.request_user_input(
                        question=prompt_text,
                        options=["Start a new project here", "Point to a different directory"],
                        multi_select=False,
                        input_type="confirm",
                        allow_custom=True,
                        source="workspace_check",
                    )
                    answer = str(reply.get("answer") or "").strip().lower()
                    if bool(reply.get("skipped")) or (
                        "different" not in answer and "other" not in answer and answer not in {"no", "cancel"}
                    ):
                        self.session.workspace_confirmed = True
                    else:
                        yield AgentEvent.agent_error(
                            f"Open the target directory in KRYTH before continuing (current workspace: `{self.session.config.cwd}`).",
                            details={
                                "ambiguous_workspace": True,
                                "workspace": str(self.session.config.cwd),
                            },
                        )
                        return
                else:
                    clarification = (
                        f"Clarification needed: {hint}"
                        if question in hint
                        else f"Clarification needed: {hint}\n\n{question}"
                    )
                    yield AgentEvent.agent_error(
                        clarification,
                        details={
                            "ambiguous_workspace": True,
                            "workspace": str(self.session.config.cwd),
                        },
                    )
                    return

        checkpoint_steps = (initial_task.get("steps") or []) if resumed_incomplete_task else []
        execution_task_id = initial_task.get("task_id") if resumed_incomplete_task else None
        self.execution_recorder.start(
            message,
            task_id=execution_task_id,
            plan=[step.get("description", "") for step in checkpoint_steps],
        )
        # Ensure a DevelopmentSupervisor task checkpoint exists for this turn.
        # This persists the task ID and step state so an interrupted task can
        # resume from its last verified step. Tests may inject a mock session
        # whose development_supervisor lacks begin_task; guard against that.
        # When this turn is not resuming an existing task it always starts a
        # fresh one, so no step from an earlier session can drive the
        # continuation loop.
        if not resumed_incomplete_task:
            begin_task = getattr(self.session.development_supervisor, "begin_task", None)
            if begin_task:
                begin_task(message, force=True)
        self.execution_recorder.set_phase("UNDERSTAND")
        try:
            if self.session is not None:
                self.session.inject_workspace_memory(message)
        except Exception:
            pass
        yield AgentEvent.agent_start(message)
        # The user's objective authorizes ordinary, in-scope work for this
        # turn. Hard safety floors (CRITICAL/HIGH, credentials, outside
        # workspace, PLAN/MANUAL) remain enforced by ApprovalManager. Explicit
        # Request Review (ON_REQUEST) keeps asking per mutating action.
        policy_value = getattr(self.config.approval, "value", str(self.config.approval))
        if (
            policy_value != "on_request"
            and self.session is not None
            and hasattr(self.session, "begin_task_authorization")
        ):
            try:
                self.session.begin_task_authorization(message)
            except Exception:
                logger.debug("Task authorization could not be started", exc_info=True)
        final_response: str | None = None
        finalized = False
        try:
            # --- Continuation loop: keep turning until the task is verified
            # complete or blocked. A single _agentic_loop() pass may not finish
            # all requirements; the loop resumes from the last verified state.
            max_continuations = self.config.max_continuations if hasattr(self.config, 'max_continuations') else 3
            max_total_turns = int(getattr(self.config, "max_total_turns", 200) or 200)
            max_total_tokens = int(getattr(self.config, "max_total_tokens", 5_000_000) or 5_000_000)
            global_turns = 0
            global_tokens = 0
            budget_exhausted = False
            current_task: dict[str, Any] = {}
            continuation = 0
            continuation_prompt = ""
            self._budget_max_turns = max_total_turns
            self._budget_max_tokens = max_total_tokens
            self._budget_turns_used = 0
            self._budget_tokens_used = 0
            self._budget_exhausted = False
            while True:
                if global_turns >= max_total_turns or global_tokens >= max_total_tokens:
                    budget_exhausted = True
                    break
                global_turns += 1
                self.session.inc_turn()
                self.session.note_prompt(message if continuation == 0 else
                                         f"[continuation {continuation}] {message}")
                self.session.reset_turn_usage()
                if continuation == 0 and images:
                    self.session.context_manager.add_user_message(
                        message,
                        images=images,
                    )
                    self._log_event("user_message", message, role="user")
                else:
                    user_text = message if continuation == 0 else continuation_prompt
                    self.session.context_manager.add_user_message(user_text)
                    self._log_event("user_message", user_text, role="user")

                tool_calls_made = False
                error_occurred = False
                async for event in self._agentic_loop():
                    event = self._attribute_to_active_task(event)
                    if event.type == AgentEventType.CONTEXT_BUDGET:
                        self.execution_recorder.record_context_budget(event.data.get("context_budget") or {})
                    elif event.type == AgentEventType.USAGE:
                        self.execution_recorder.record_usage(event.data.get("usage") or {})
                    elif event.type == AgentEventType.AGENT_ERROR:
                        error_occurred = True
                        self.execution_recorder.set_phase("RECOVER")
                        self.execution_recorder.record_error(
                            str(event.data.get("error") or "Agent request failed"),
                            event.data.get("details"),
                        )
                        self._learn_from_agent_error(
                            str(event.data.get("error") or "Agent request failed"),
                            event.data.get("details"),
                        )
                    elif event.type == AgentEventType.TOOL_CALL_START:
                        tool_calls_made = True
                        call_id = str(event.data.get("call_id", ""))
                        name = str(event.data.get("name", "unknown"))
                        arguments = event.data.get("arguments") or {}
                        self.execution_recorder.set_phase(self._phase_for_tool(name, arguments))
                        self.execution_recorder.tool_started(call_id, name, arguments)
                        self._tool_started_at[call_id] = time.perf_counter()
                    elif event.type == AgentEventType.TEXT_COMPLETE:
                        final_response = event.data.get("content")
                    yield event

                await self.session.hook_system.trigger_after_agent(message, final_response)
                if tool_calls_made and hasattr(self.session, "refresh_project_context"):
                    try:
                        self.session.refresh_project_context()
                    except Exception:
                        pass
                # Reload authoritative task state from disk BEFORE saving the
                # session checkpoint so tool updates (e.g. PlanTool) are never
                # clobbered by stale in-memory supervisor state.
                supervisor = self.session.development_supervisor
                if hasattr(supervisor, "_load"):
                    supervisor.state = supervisor._load()
                self.session.save_checkpoint()

                turn_usage = getattr(self.session, "turn_usage", None)
                pass_tokens = int(
                    getattr(turn_usage, "total_tokens", 0)
                    or (getattr(turn_usage, "prompt_tokens", 0) + getattr(turn_usage, "completion_tokens", 0))
                )
                global_turns = max(global_turns, self._budget_turns_used)
                global_tokens = max(global_tokens + pass_tokens, self._budget_tokens_used)

                if hasattr(supervisor, "_load"):
                    supervisor.state = supervisor._load()
                current_task = supervisor.state.get("task_checkpoint") or {}
                task_status = current_task.get("status")
                if self._budget_exhausted:
                    budget_exhausted = True
                    break
                if task_status in {TASK_COMPLETED_STATE, TASK_FAILED, TASK_BLOCKED}:
                    break
                # If no tool calls were made this pass, or an error terminated
                # the pass, do not fabricate a continuation turn.
                if not tool_calls_made or error_occurred:
                    break

                pending_steps = current_task.get("pending_steps") or []
                benchmark_phases = supervisor.state.get("benchmark_phases") or {}
                unverified_phases = (
                    bool(benchmark_phases)
                    and hasattr(supervisor, "all_benchmark_phases_verified")
                    and not supervisor.all_benchmark_phases_verified()
                )
                has_remaining_work = bool(pending_steps) or unverified_phases

                # If the model finished its response cleanly (no pending tool
                # calls) and no tracked plan steps or benchmark phases remain,
                # mark the checkpoint completed and stop instead of looping.
                if self._loop_finished_cleanly and not has_remaining_work:
                    if (
                        task_status == TASK_RUNNING
                        and not current_task.get("failed_steps")
                        and hasattr(supervisor, "set_task_status")
                    ):
                        supervisor.set_task_status(TASK_COMPLETED_STATE, "Completed.")
                        current_task = supervisor.state.get("task_checkpoint") or {}
                    break

                # Never inject an ungrounded continuation prompt when neither
                # pending plan steps nor unverified benchmark phases remain.
                if not has_remaining_work:
                    break

                # Enforce global budgets before stopping on max_continuations so
                # exhausted budgets transition deterministically to TASK_BLOCKED.
                if global_turns >= max_total_turns or global_tokens >= max_total_tokens:
                    budget_exhausted = True
                    break

                continuation += 1
                if continuation >= max_continuations:
                    # Reached continuation limit without completion; report
                    # the current state so the user can decide next steps.
                    break

                if unverified_phases:
                    continuation_prompt = (
                        "Continue the task. Resume from the last verified state. "
                        "Remaining work: inspect current checkpoint and complete pending benchmark phases."
                    )
                else:
                    continuation_prompt = (
                        "Continue the task. Resume from the last verified state. "
                        f"Remaining plan steps: {'; '.join(pending_steps)}"
                    )

            if budget_exhausted:
                supervisor = self.session.development_supervisor
                if hasattr(supervisor, "set_task_status"):
                    supervisor.set_task_status(
                        TASK_BLOCKED,
                        f"Global budget exhausted ({global_turns} turns, {global_tokens} tokens).",
                    )
                    current_task = supervisor.state.get("task_checkpoint") or {}
                yield AgentEvent.agent_error(
                    "Task stopped: the global turn/token budget was exhausted.",
                    details={
                        "budget_exhausted": True,
                        "global_turns": global_turns,
                        "global_tokens": global_tokens,
                        "max_total_turns": max_total_turns,
                        "max_total_tokens": max_total_tokens,
                    },
                )

            task_relevant = resumed_incomplete_task or current_task.get("task_id") != initial_task_id
            task_checkpoint = current_task if task_relevant else None
            task_status = task_checkpoint.get("status") if task_checkpoint else None
            _status_to_execution = {
                TASK_COMPLETED_STATE: ExecutionStatus.TASK_COMPLETED,
                TASK_FAILED: ExecutionStatus.ACTION_FAILED,
                TASK_BLOCKED: ExecutionStatus.TASK_BLOCKED,
                TASK_AWAITING_APPROVAL: ExecutionStatus.TASK_AWAITING_APPROVAL,
                TASK_VERIFICATION_REQUIRED: ExecutionStatus.TASK_VERIFICATION_REQUIRED,
                TASK_VERIFIED: ExecutionStatus.TASK_COMPLETED,
            }
            execution_status = _status_to_execution.get(task_status)
            if task_status == TASK_PENDING or task_status == TASK_RUNNING:
                execution_status = ExecutionStatus.TASK_PARTIAL
            self.execution_recorder.finalize(final_response, task_checkpoint=task_checkpoint)
            finalized = True
            # Task completion is recorded in the execution record and the task
            # checkpoint. It is deliberately NOT appended to persistent memory:
            # doing that on every turn flooded the system prompt with repeated
            # "Task completed" lines and crowded out real preferences.
            yield AgentEvent.agent_end(
                final_response,
                self.session.last_usage,
                execution_status=execution_status,
                task_checkpoint=task_checkpoint,
                execution_record=str(self.execution_recorder.path) if self.execution_recorder.path else None,
                interruption_type=getattr(self, 'interruption_type', None),
                interruption_reason=getattr(self, 'interruption_reason', None),
                interruption_exception=getattr(self, 'interruption_exception', None),
            )
        finally:
            if self.session is not None and hasattr(self.session, "end_task_authorization"):
                try:
                    self.session.end_task_authorization()
                except Exception:
                    pass
            if self.session is not None and not finalized:
                self.session.cancel_pending_user_inputs("Agent run interrupted.")
                self.session.cancel_pending_plan_reviews("Agent run interrupted.")
                self.session.cancel_pending_mcp_auths("Agent run interrupted.")
            if not finalized:
                current_task = self.session.development_supervisor.state.get("task_checkpoint") or {}
                relevant = resumed_incomplete_task or current_task.get("task_id") != initial_task_id
                exc_type, exc_value, exc_tb = sys.exc_info()
                if exc_type is asyncio.CancelledError:
                    self.interruption_type = InterruptionType.USER_CANCELLED
                    self.interruption_reason = "User cancelled the turn (Ctrl+C or interrupt)."
                    self.interruption_exception = None
                elif isinstance(exc_value, ContextBudgetExceeded):
                    self.interruption_type = InterruptionType.CONTEXT_LIMIT_REACHED
                    cause = exc_value.cause or "local_exhaustion"
                    self.interruption_reason = (
                        f"Context budget exceeded: {exc_value} "
                        f"(estimated {exc_value.estimated_tokens} tokens / "
                        f"{exc_value.context_window} window; cause: {cause}). "
                        "Inspect current state before resuming."
                    )
                    self.interruption_exception = exc_value
                elif exc_type is TimeoutError:
                    self.interruption_type = InterruptionType.TOOL_TIMEOUT
                    self.interruption_reason = f"A tool call exceeded its timeout: {exc_value}"
                    self.interruption_exception = exc_value
                elif exc_type is ConnectionError or exc_type is OSError:
                    self.interruption_type = InterruptionType.CONNECTION_FAILED
                    self.interruption_reason = f"Connection failed: {exc_value}"
                    self.interruption_exception = exc_value
                elif exc_type is MemoryError:
                    # MemoryError is process RAM exhaustion, not model context overflow.
                    # Classify as generic execution interrupted so it is not confused
                    # with a context-window limit being reached.
                    self.interruption_type = InterruptionType.EXECUTION_INTERRUPTED
                    self.interruption_reason = f"Process memory exhausted: {exc_value}"
                    self.interruption_exception = exc_value
                elif exc_type is not None:
                    self.interruption_type = InterruptionType.EXECUTION_INTERRUPTED
                    self.interruption_reason = f"Execution interrupted: {exc_type.__name__}: {exc_value}"
                    self.interruption_exception = exc_value
                else:
                    self.interruption_type = InterruptionType.EXECUTION_INTERRUPTED
                    self.interruption_reason = "Execution was interrupted before completion."
                    self.interruption_exception = None
                self.execution_recorder.finalize(
                    final_response,
                    task_checkpoint=current_task if relevant else None,
                    interrupted=True,
                    interruption_type=self.interruption_type,
                    interruption_reason=self.interruption_reason,
                    interruption_exception=self.interruption_exception,
                )

    def _learn_from_agent_error(
        self, error: str, details: dict[str, Any] | None = None
    ) -> None:
        store = getattr(self, "failure_learning", None)
        if store is None:
            return
        try:
            task_id = getattr(self.session, "current_authorization_id", None) if self.session else None
            lesson = store.record_failure(
                "agent",
                details if isinstance(details, dict) else {},
                error,
                task_id=task_id,
            )
            if lesson.occurrence_count > 1:
                logger.info(
                    "Repeated agent failure %s (%s): %s",
                    lesson.operation_key,
                    lesson.failure_category,
                    lesson.corrective_action,
                )
        except Exception:
            logger.debug("Failure learning record failed", exc_info=True)

    def _learn_from_tool_outcome(self, tool_call: Any, result: Any) -> None:
        """Persist failure lessons and flag identical repeated failures."""
        store = getattr(self, "failure_learning", None)
        if store is None:
            return
        try:
            name = str(getattr(tool_call, "name", "unknown") or "unknown")
            params = getattr(tool_call, "arguments", None) or {}
            metadata = result.metadata if isinstance(getattr(result, "metadata", None), dict) else {}
            task_id = getattr(self.session, "current_authorization_id", None) if self.session else None
            if not getattr(result, "success", False):
                raw_category = metadata.get("error_category")
                lesson = store.record_failure(
                    name,
                    params,
                    getattr(result, "error", None)
                    or getattr(result, "output", None)
                    or "Tool execution failed",
                    task_id=task_id,
                    error_category=str(raw_category) if raw_category else None,
                )
                result.metadata["failure_lesson_id"] = lesson.lesson_id
                result.metadata["failure_operation_key"] = lesson.operation_key
                if lesson.occurrence_count > 1:
                    result.metadata["repeat_failure"] = True
                    result.metadata["known_corrective_action"] = lesson.corrective_action
                    hint = (
                        f"\n\n[Failure learning] This identical operation failed "
                        f"{lesson.occurrence_count} times. Do not repeat it unchanged. "
                        f"Corrective action: {lesson.corrective_action}"
                    )
                    if getattr(result, "error", None):
                        result.error = f"{result.error}{hint}"
                    else:
                        result.error = hint.strip()
            else:
                verified = bool(
                    getattr(result, "expected_state_verified", False)
                    or metadata.get("verified")
                    or metadata.get("passed")
                )
                store.record_correction(
                    name,
                    params,
                    verification_result=(
                        "verified: operation succeeded after correction"
                        if verified
                        else "observed: operation succeeded after correction"
                    ),
                )
        except Exception:
            logger.debug("Failure learning record failed", exc_info=True)

    @staticmethod
    def _phase_for_tool(name: str, arguments: dict) -> str:
        if name == "plan":
            return "PLAN"
        if name in {"read", "list_directories", "grep", "glob", "search", "fetch", "memory"}:
            return "INSPECT"
        return "EXECUTE"
    
    def _capture_shadow_baseline(self) -> None:
        """Capture a pre-mutation shadow-git baseline commit once per turn."""
        if self._turn_baseline_commit is not None:
            return
        sg = getattr(self.session, "shadow_git", None) if self.session else None
        if sg is not None and getattr(sg, "available", lambda: False)():
            try:
                self._turn_baseline_commit = sg.snapshot("pre-mutation-baseline")
            except Exception:
                self._turn_baseline_commit = None

    @staticmethod
    def _collect_tool_images(result, sink: list[dict[str, str]]) -> None:
        """Copy tool-produced pictures into ``sink`` for the next user turn.

        A tool result carries text only. Tools that can see the screen
        expose their picture in ``metadata['images']``; the
        turn adds them as a user message so the model really looks at them.
        """
        metadata = getattr(result, "metadata", None)
        if not isinstance(metadata, dict):
            return
        images = metadata.get("images")
        if not isinstance(images, list):
            return
        for image in images:
            if not isinstance(image, dict):
                continue
            url = image.get("data_url")
            if isinstance(url, str) and url.startswith("data:image/"):
                sink.append(
                    {
                        "name": str(image.get("name") or "screenshot.png"),
                        "data_url": url,
                    }
                )

    def _log_event(
        self,
        event_type: str,
        content: str,
        *,
        role: str | None = None,
        call_id: str | None = None,
        tool_name: str | None = None,
    ) -> None:
        """Record an immutable entry in the session's append-only SQLite WAL event log."""
        event_log = getattr(self.session, "event_log", None) if self.session else None
        if event_log is not None:
            try:
                event_log.append_event(
                    event_type,
                    content,
                    role=role,
                    call_id=call_id,
                    tool_name=tool_name,
                )
            except Exception:
                pass

    def _restore_shadow_baseline(self) -> str | None:
        """Roll workspace files back to the latest safe shadow-git checkpoint."""
        sg = getattr(self.session, "shadow_git", None) if self.session else None
        if sg is None or not getattr(sg, "available", lambda: False)():
            return None
        commit = self._turn_baseline_commit
        if not commit and hasattr(self.session, "checkpoints") and hasattr(sg, "get_commit"):
            try:
                cps = self.session.checkpoints() or []
                for cp in reversed(cps):
                    mapped = sg.get_commit(getattr(cp, "id", ""))
                    if mapped:
                        commit = mapped
                        break
            except Exception:
                commit = None
        if commit and sg.restore(commit):
            return commit
        return None

    # Tools that change source files, so the environment fingerprint must be
    # in context before the first one runs.
    _WRITE_TOOL_NAMES = {"write", "write_file", "edit", "edit_file", "multi_write", "apply_patch"}

    def _ensure_project_environment(self) -> None:
        """Inject the <project_environment> block once, before the first write."""
        session = self.session
        if session is None:
            return
        manager = getattr(session, "context_manager", None)
        if manager is None or getattr(manager, "project_environment", None):
            return
        try:
            block = ensure_project_environment(self.config.cwd)
            manager.set_project_environment(block)
        except Exception:
            return

    def _dom_evaluator(self):
        """Optional JS evaluator from the live preview, when one is attached."""
        registry = getattr(self.session, "tool_registry", None)
        tool = registry.get("browser") if registry is not None else None
        candidate = getattr(tool, "audit_page_dom", None)
        if callable(candidate):
            return candidate
        browser = getattr(self.session, "browser_manager", None)
        for name in ("audit_page_dom", "evaluate_js", "evaluate"):
            candidate = getattr(browser, name, None)
            if callable(candidate):
                return candidate
        return None

    def _completion_gate(self) -> TurnCompletionGate:
        if self._turn_gate is None:
            verifier = PostWriteVerifier(
                self.config.cwd,
                timeout=float(getattr(self.config, "verify_timeout_seconds", 180.0) or 180.0),
                check_imports=bool(getattr(self.config, "verify_imports", True)),
                check_stubs=bool(getattr(self.config, "verify_stubs", True)),
                run_targeted_tests=bool(getattr(self.config, "verify_targeted_tests", True)),
            )
            self._turn_gate = TurnCompletionGate(
                self.config.cwd,
                verifier=verifier,
                dom_evaluator=self._dom_evaluator(),
                allow_stubs=self._allow_stubs,
                check_orphans=bool(getattr(self.config, "verify_orphans", True)),
            )
        return self._turn_gate

    async def _check_before_completion(self) -> GateResult | None:
        """Block turn completion while modified code fails its harness check."""
        if self.session is None or self.session.context_manager is None:
            return None
        try:
            return await self._completion_gate().check()
        except Exception as exc:
            # A crash inside the gate must never look like a clean turn.
            detail = f"{type(exc).__name__}: {exc}".strip()
            self._gate_failure = detail
            try:
                self.execution_recorder.record_error(
                    "Post-write verification crashed",
                    {"error": detail},
                )
            except Exception:
                pass
            return GateResult(
                blocked=False,
                warning=(
                    "The post-write check crashed, so this change was not "
                    f"verified: {detail}"
                ),
            )

    async def _agentic_loop(self) -> AsyncGenerator[AgentEvent, None]:

        self._loop_finished_cleanly = False
        self._turn_baseline_commit = None
        self._turn_gate = None
        max_turns = self.config.max_turns

        for i in range(max_turns):
            max_b_turns = getattr(self, "_budget_max_turns", None)
            max_b_tokens = getattr(self, "_budget_max_tokens", None)
            used_b_turns = int(getattr(self, "_budget_turns_used", 0))
            used_b_tokens = int(getattr(self, "_budget_tokens_used", 0))
            if (max_b_turns is not None and used_b_turns >= max_b_turns) or (
                max_b_tokens is not None and used_b_tokens >= max_b_tokens
            ):
                self._budget_exhausted = True
                return
            self._budget_turns_used = used_b_turns + 1
            if i:
                self.execution_recorder.set_phase("CONTINUE")
            self.execution_recorder.set_phase("PLAN")

            if hasattr(self.session.mcp_manager, "evict_idle"):
                await self.session.mcp_manager.evict_idle(self.session.tool_registry)

            response_text = ""
            reasoning_text = ""
            reasoning_done = False

            # Prune before compacting: a tool-heavy turn can blow past the context
            # window without ever reaching the end of the loop.
            tool_schemas = self.session.tool_registry.get_schemas()

            self.session.context_manager.prune_tool_outputs()

            # Rolling context compaction: keep the goal, project fingerprint,
            # modified files and latest error while summarising old tool output.
            capabilities = self.config.model_capabilities
            try:
                message_count = int(getattr(self.session.context_manager, "message_count", 0) or 0)
            except (TypeError, ValueError):
                message_count = 0
            if message_count > 40 and (capabilities.lean_context or message_count > 80):
                self.session.context_manager.rolling_compact()

            # Auto-compact before sending the model request when context pressure
            # exceeds the configured threshold. Estimate the serialized request
            # first so compaction can decide whether it's needed.
            current_messages = self.session.context_manager.get_messages()
            context_window = self.config.effective_context_window
            request_estimate = estimate_request_tokens(
                current_messages,
                tool_schemas if tool_schemas else None,
                model=self.config.model_name,
                tokenizer_encoding=self.config.effective_tokenizer_encoding,
            )
            task_snapshot = build_compaction_task_snapshot(self.session)
            compaction_result = await self.session.chat_compactor.auto_compact(
                self.session.context_manager,
                request_estimate=request_estimate,
                context_window=context_window,
                task_snapshot=task_snapshot,
            )
            if compaction_result:
                yield AgentEvent.compaction_done(
                    previous_estimate=compaction_result.previous_estimate,
                    new_estimate=compaction_result.new_estimate,
                    previous_utilization=compaction_result.previous_utilization,
                    new_utilization=compaction_result.new_utilization,
                    messages_compacted=compaction_result.messages_compacted,
                    messages_preserved=compaction_result.messages_preserved,
                )

            tool_calls: list[ToolCall] = []
            usage: TokenUsage | None = None
            llm_started = time.perf_counter()
            reasoning_started: float | None = None
            thought_parser = _ThoughtTagStreamParser()

            def _reasoning_elapsed_ms() -> float | None:
                if reasoning_started is None:
                    return None
                return (time.perf_counter() - reasoning_started) * 1000.0

            async for event in self.session.client.chat_completion(
                self.session.context_manager.get_messages(),
                tools=tool_schemas if tool_schemas else None,
                stream=True,
            ):
                if event.type == StreamEventType.REASONING_DELTA:
                    if not event.reasoning_delta:
                        continue
                    if not reasoning_text and not str(event.reasoning_delta).strip():
                        continue
                    if reasoning_started is None:
                        reasoning_started = time.perf_counter()
                    reasoning_text += event.reasoning_delta
                    yield AgentEvent.reasoning_delta(event.reasoning_delta)
                elif event.type == StreamEventType.TEXT_DELTA:
                    if not event.text_delta:
                        continue
                    raw_chunk = getattr(event.text_delta, "content", event.text_delta)
                    if not isinstance(raw_chunk, str) or not raw_chunk:
                        continue
                    for kind, piece in thought_parser.feed(raw_chunk):
                        if kind == "thought":
                            if not reasoning_text and not piece.strip():
                                continue
                            if reasoning_started is None:
                                reasoning_started = time.perf_counter()
                            reasoning_text += piece
                            yield AgentEvent.reasoning_delta(piece)
                        else:
                            if reasoning_text and not reasoning_done:
                                reasoning_done = True
                                if reasoning_text.strip():
                                    yield AgentEvent.reasoning_complete(
                                        reasoning_text,
                                        duration_ms=_reasoning_elapsed_ms(),
                                    )
                            response_text += piece
                            yield AgentEvent.text_delta(piece)
                elif event.type == StreamEventType.TOOL_CALL_COMPLETE:
                    if event.tool_call:
                        tool_calls.append(event.tool_call)
                elif event.type == StreamEventType.MESSAGE_COMPLETE:
                    if event.reasoning_delta and not reasoning_text:
                        if reasoning_started is None:
                            reasoning_started = time.perf_counter()
                        reasoning_text = event.reasoning_delta
                        yield AgentEvent.reasoning_delta(event.reasoning_delta)
                    if event.usage:
                        usage = event.usage
                        self.session.last_usage = event.usage
                        self.session.turn_usage += event.usage
                        self._budget_tokens_used = int(getattr(self, "_budget_tokens_used", 0)) + int(
                            getattr(event.usage, "total_tokens", 0)
                            or (
                                getattr(event.usage, "prompt_tokens", 0)
                                + getattr(event.usage, "completion_tokens", 0)
                            )
                        )
                        yield AgentEvent.usage(event.usage, self.session.turn_usage)
                    if event.text_delta:
                        raw_chunk = getattr(event.text_delta, "content", event.text_delta)
                        if isinstance(raw_chunk, str) and raw_chunk:
                            for kind, piece in thought_parser.feed(raw_chunk):
                                if kind == "thought":
                                    if reasoning_started is None:
                                        reasoning_started = time.perf_counter()
                                    reasoning_text += piece
                                    yield AgentEvent.reasoning_delta(piece)
                                else:
                                    if reasoning_text and not reasoning_done:
                                        reasoning_done = True
                                        yield AgentEvent.reasoning_complete(
                                            reasoning_text,
                                            duration_ms=_reasoning_elapsed_ms(),
                                        )
                                    response_text += piece
                                    yield AgentEvent.text_delta(piece)
                    if event.tool_calls:
                        tool_calls.extend(event.tool_calls)
                elif event.type == StreamEventType.CONTEXT_BUDGET:
                    budget = event.context_budget or {}
                    self.session.context_budget_history.append(budget)
                    if len(self.session.context_budget_history) > 32:
                        del self.session.context_budget_history[:-32]
                    yield AgentEvent.context_budget(budget)
                elif event.type == StreamEventType.ERROR:
                    for kind, piece in thought_parser.flush():
                        if kind == "thought":
                            reasoning_text += piece
                            yield AgentEvent.reasoning_delta(piece)
                        else:
                            response_text += piece
                            yield AgentEvent.text_delta(piece)
                    if reasoning_text and not reasoning_done:
                        reasoning_done = True
                        yield AgentEvent.reasoning_complete(
                            reasoning_text,
                            duration_ms=_reasoning_elapsed_ms(),
                        )
                    if event.context_budget:
                        self.session.context_budget_history.append(event.context_budget)
                        if len(self.session.context_budget_history) > 32:
                            del self.session.context_budget_history[:-32]
                    yield AgentEvent.agent_error(
                        event.error or "Unknown error occurred.",
                        details={"context_budget": event.context_budget} if event.context_budget else None,
                    )
                    self.execution_recorder.record_llm_call((time.perf_counter() - llm_started) * 1000.0)
                    return

            for kind, piece in thought_parser.flush():
                if kind == "thought":
                    if reasoning_started is None:
                        reasoning_started = time.perf_counter()
                    reasoning_text += piece
                    yield AgentEvent.reasoning_delta(piece)
                else:
                    if reasoning_text and not reasoning_done:
                        reasoning_done = True
                        yield AgentEvent.reasoning_complete(
                            reasoning_text,
                            duration_ms=_reasoning_elapsed_ms(),
                        )
                    response_text += piece
                    yield AgentEvent.text_delta(piece)

            self.execution_recorder.record_llm_call((time.perf_counter() - llm_started) * 1000.0)

            # Reasoning with no answer after it: the model went straight to
            # tool calls, so nothing else will close the block.
            if reasoning_text and not reasoning_done:
                yield AgentEvent.reasoning_complete(
                    reasoning_text,
                    duration_ms=_reasoning_elapsed_ms(),
                )

            self.session.context_manager.add_assistant_message(
                response_text or None,
                [
                    {
                        'id': tc.call_id,
                        'type': 'function',
                        'function': {
                            'name': tc.name,
                            'arguments': json.dumps(tc.arguments),
                        },
                    }
                    for tc in tool_calls
                ]
                if tool_calls
                else None,
                reasoning=reasoning_text,
            )

            if response_text:
                if tool_calls:
                    milestone = response_text.strip()
                    if milestone and not is_trivial_tool_preamble(milestone):
                        yield AgentEvent.milestone_text(
                            milestone,
                            task_id=getattr(self.session, "active_task_id", None) or "default",
                        )
                        self._log_event("milestone_text", milestone, role="assistant")
                else:
                    yield AgentEvent.text_complete(response_text)
                    self._log_event("assistant_message", response_text, role="assistant")
                    self.session.loop_detector.record_action(
                        'response',
                        text=response_text
                    )
            
            if not tool_calls:
                gate_result = await self._check_before_completion()
                if gate_result is not None and gate_result.warning:
                    warning = gate_result.warning
                    yield AgentEvent.milestone_text(
                        warning,
                        task_id=getattr(self.session, "active_task_id", None) or "default",
                    )
                    self._log_event("verification_warning", warning, role="system")
                if gate_result is not None and gate_result.blocked:
                    self.execution_recorder.set_phase("RECOVER")
                    self.execution_recorder.record_error(
                        "Post-write verification failed",
                        {
                            "checks": gate_result.checks,
                            "halting": gate_result.halted,
                        },
                    )
                    if gate_result.halted:
                        self.interruption_type = InterruptionType.EXECUTION_INTERRUPTED
                        self.interruption_reason = (
                            "Stopped after repeated post-write verification failure: "
                            "the reported compiler, linter or layout error was not fixed."
                        )
                        yield AgentEvent.agent_error(
                            gate_result.feedback or "Post-write verification failed.",
                            details={
                                "verification_failed": True,
                                "halting": True,
                                "attempts": self._completion_gate().attempts,
                                "checks": gate_result.checks,
                            },
                        )
                        return
                    self.session.context_manager.add_user_message(
                        gate_result.feedback or "Post-write verification failed. Fix the errors."
                    )
                    self._budget_turns_used = int(getattr(self, "_budget_turns_used", 0)) + 1
                    continue

                if usage:
                    self.session.context_manager.set_latest_usage(usage)
                    self.session.context_manager.add_usage(usage)

                self._loop_finished_cleanly = True
                return
            
            tool_call_results: list[ToolResultMessage] = []
            # Pictures captured by a tool. A tool result is text-only,
            # so they ride on the next user turn.
            tool_result_images: list[dict[str, str]] = []

            # Partition incoming tool_calls into contiguous runs of read-only
            # calls (batched with asyncio.gather) and mutating calls (executed
            # sequentially in emitted order, so side effects and approval
            # dialogs stay deterministic). Read-only calls that may require
            # approval (out-of-workspace targets) are treated as mutating to
            # avoid interleaving approval prompts.
            max_retries = 3

            async def _execute_one(tool_call):
                """Run a single tool call (invoke + at most one retry) and
                return (final_result, intermediate_results)."""
                intermediate_results = []
                loop_guard = getattr(self, "_loop_guard", None)
                if loop_guard is not None:
                    loop_guard.record_call(tool_call.name, tool_call.arguments)
                if str(tool_call.name or "").lower() in self._WRITE_TOOL_NAMES:
                    self._ensure_project_environment()
                parse_error = parse_error_from(tool_call.arguments)
                if parse_error:
                    # Structured, non-retryable error so the model can send a
                    # cleaner call next turn instead of the turn crashing.
                    result = ToolResult.error_result(
                        parse_error,
                        metadata={
                            "tool_name": tool_call.name,
                            "parse_error": True,
                            "error_category": "ARGUMENT_PARSING_ERROR",
                            "error_retryable": False,
                        },
                    )
                else:
                    result = await self.session.tool_registry.invoke(
                        tool_call.name,
                        tool_call.arguments,
                        self.config.cwd,
                        self.session.hook_system,
                        self.session.approval_manager,
                        progress_callback=self.progress_callback,
                        call_id=tool_call.call_id,
                        task_id=getattr(self.session, "current_authorization_id", None),
                    )

                # --- Autonomous recovery: retry failed, retryable calls.
                if not result.success:
                    recovery_stop = result.metadata.get("recovery_stop", False)
                    # Retries are only safe for read-only tools that failed for a
                    # transient reason. Mutating tools (write/edit/patch/bash) are
                    # never retried automatically -- a partial side effect must be
                    # inspected by the model before another attempt.
                    tool = self.session.tool_registry.get(tool_call.name)
                    is_retryable = should_retry_tool_result(
                        tool, tool_call.arguments or {}, result
                    )
                    if is_retryable and not recovery_stop:
                        await asyncio.sleep(0.25)
                        self.execution_recorder.record_retry(
                            tool_call.call_id,
                            f"Retry 1/{max_retries} after failure: {result.error}",
                            idempotent=True,
                        )
                        self.execution_recorder.set_phase("RECOVER")
                        intermediate_results.append(result)
                        result = await self.session.tool_registry.invoke(
                            tool_call.name,
                            tool_call.arguments,
                            self.config.cwd,
                            self.session.hook_system,
                            self.session.approval_manager,
                            progress_callback=self.progress_callback,
                            call_id=tool_call.call_id,
                            task_id=getattr(self.session, "current_authorization_id", None),
                        )

                started_at = self._tool_started_at.pop(
                    tool_call.call_id, time.perf_counter()
                )
                self.execution_recorder.tool_completed(
                    tool_call.call_id,
                    result,
                    duration_ms=(time.perf_counter() - started_at) * 1_000,
                )
                if tool_call.name == "plan" and isinstance(
                    result.metadata.get("steps"), list
                ):
                    self.execution_recorder.set_plan(
                        [
                            f"[{step.get('id')}] {step.get('content')} ({step.get('status')})"
                            for step in result.metadata["steps"]
                            if isinstance(step, dict)
                        ]
                    )
                if not result.success:
                    self.execution_recorder.set_phase("RECOVER")
                elif result.execution_status in {
                    ExecutionStatus.STATE_VERIFIED,
                    ExecutionStatus.TASK_COMPLETED,
                }:
                    self.execution_recorder.set_phase("VERIFY")
                else:
                    self.execution_recorder.set_phase("OBSERVE")

                self._log_event(
                    "tool_result",
                    result.to_model_output(),
                    role="tool",
                    call_id=tool_call.call_id,
                    tool_name=tool_call.name,
                )
                if loop_guard is not None:
                    loop_guard.record_result(
                        success=bool(result.success),
                        error=result.error or (None if result.success else result.output),
                    )
                self._learn_from_tool_outcome(tool_call, result)

                return result, intermediate_results

            def _is_read_only(tc):
                if tc.name in {"ask_user", "request_plan_review", "plan"}:
                    return False
                from tools.registry import ToolRegistry
                from tools.base import ToolInvocation
                tool = self.session.tool_registry.get(tc.name)
                if tool is None:
                    return False
                params = tc.arguments or {}
                try:
                    if tool.is_mutating(params):
                        return False
                except Exception:
                    return False
                try:
                    invocation = ToolInvocation(params=params, cwd=self.config.cwd)
                    outside = ToolRegistry._outside_workspace_targets(tool, invocation)
                    if outside:
                        return False
                except Exception:
                    return False
                return True

            i = 0
            n = len(tool_calls)
            while i < n:
                if _is_read_only(tool_calls[i]):
                    batch = []
                    while i < n and _is_read_only(tool_calls[i]):
                        batch.append(tool_calls[i])
                        i += 1
                    for tc in batch:
                        yield AgentEvent.tool_call_start(
                            tc.call_id, tc.name, tc.arguments
                        )
                        self.session.loop_detector.record_action(
                            "tool_call", tool_name=tc.name, args=tc.arguments
                        )
                    # Each coroutine converts ordinary exceptions into a failed
                    # ToolResult so a single bad tool cannot drop its siblings'
                    # results, while cancellation still propagates (and is never
                    # masked as a tool error) so the turn unwinds cleanly.
                    async def _run_one(tool_call):
                        try:
                            return await _execute_one(tool_call)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:  # pragma: no cover - defensive
                            return (
                                ToolResult.error_result(
                                    f"Tool execution failed: {type(exc).__name__}: {exc}"
                                ),
                                [],
                            )

                    outcomes = await asyncio.gather(
                        *[_run_one(tc) for tc in batch]
                    )
                    # Preserve the original emitted tool_calls order for both
                    # completion events and ContextManager tool results.
                    for tc, outcome in zip(batch, outcomes):
                        if isinstance(outcome, BaseException):
                            if isinstance(outcome, asyncio.CancelledError):
                                raise outcome
                            result = ToolResult.error_result(str(outcome))
                            intermediates = []
                        else:
                            result, intermediates = outcome
                        for inter in intermediates:
                            yield AgentEvent.tool_call_complete(
                                tc.call_id, tc.name, inter
                            )
                        yield AgentEvent.tool_call_complete(
                            tc.call_id, tc.name, result
                        )
                        if hasattr(self.session.loop_detector, "record_outcome"):
                            # A policy denial can never succeed on retry, so it is
                            # recorded as non-retryable instead of as thrashing.
                            self.session.loop_detector.record_outcome(
                                result.success,
                                result.error or (result.output if not result.success else None),
                                retryable=not bool(result.metadata.get("denied")),
                                timed_out=bool(result.metadata.get("timed_out")),
                            )
                        elif not result.success and result.error:
                            self.session.loop_detector.record_error(result.error)
                        tool_call_results.append(
                            ToolResultMessage(
                                tool_call_id=tc.call_id,
                                content=result.to_model_output(),
                                is_error=not result.success,
                            )
                        )
                        self._collect_tool_images(result, tool_result_images)
                else:
                    tc = tool_calls[i]
                    i += 1
                    self._capture_shadow_baseline()
                    yield AgentEvent.tool_call_start(
                        tc.call_id, tc.name, tc.arguments
                    )
                    self.session.loop_detector.record_action(
                        "tool_call", tool_name=tc.name, args=tc.arguments
                    )
                    result, intermediates = await _execute_one(tc)
                    for inter in intermediates:
                        yield AgentEvent.tool_call_complete(
                            tc.call_id, tc.name, inter
                        )
                    yield AgentEvent.tool_call_complete(
                        tc.call_id, tc.name, result
                    )
                    if hasattr(self.session.loop_detector, "record_outcome"):
                        self.session.loop_detector.record_outcome(
                            result.success,
                            result.error or (result.output if not result.success else None),
                            retryable=not bool(result.metadata.get("denied")),
                            timed_out=bool(result.metadata.get("timed_out")),
                        )
                    elif not result.success and result.error:
                        self.session.loop_detector.record_error(result.error)
                    tool_call_results.append(
                        ToolResultMessage(
                            tool_call_id=tc.call_id,
                            content=result.to_model_output(),
                            is_error=not result.success,
                        )
                    )
                    self._collect_tool_images(result, tool_result_images)

            for tool_result in tool_call_results:
                self.session.context_manager.add_tool_result(
                    tool_result.tool_call_id,
                    tool_result.content,
                )
                history = self.session.context_manager.history
                if history:
                    content = history[-1].content
                    marker = "Full output saved at: "
                    if marker in content:
                        reference = content.split(marker, 1)[1].splitlines()[0].strip()
                        self.execution_recorder.set_tool_output_reference(
                            tool_result.tool_call_id, reference
                        )

            if tool_result_images:
                self.session.context_manager.add_user_message(
                    "Screenshot(s) captured by the last tool call. Inspect them "
                    "before the next action.",
                    images=tool_result_images[:3],
                )

            # Action-loop / spiral breaker. A repeated failing call or an
            # oscillation between two errors is interrupted with a forced
            # root-cause reflection instead of another blind attempt.
            loop_guard = getattr(self, "_loop_guard", None)
            verdict = loop_guard.verdict() if loop_guard is not None else None
            if verdict is not None and loop_guard is not None:
                if loop_guard.breaks >= 2:
                    self.interruption_type = InterruptionType.EXECUTION_INTERRUPTED
                    self.interruption_reason = (
                        "Stopped: the agent repeated the same failing action after "
                        "two loop breaks. Reason: " + verdict.reason
                    )
                    yield AgentEvent.agent_error(
                        verdict.message,
                        details={
                            "loop_breaker": True,
                            "reason": verdict.reason,
                            "breaks": loop_guard.breaks,
                        },
                    )
                    return
                try:
                    self.session.context_manager.rolling_compact()
                except Exception:
                    pass
                self.execution_recorder.set_phase("RECOVER")
                self.session.context_manager.add_user_message(reflection_prompt(verdict))
                loop_guard.note_break()
                continue

            detector = self.session.loop_detector
            if hasattr(detector, "inspect"):
                loop_status = detector.inspect()
            else:
                legacy_msg = detector.check_for_loop()
                loop_status = type("_LoopStatus", (), {
                    "level": "circuit_breaker" if (legacy_msg and "Circuit breaker" in legacy_msg) else ("nudge" if legacy_msg else "none"),
                    "reason": "loop_detected",
                    "message": legacy_msg or "",
                    "repeat_count": 3 if (legacy_msg and "Circuit breaker" in legacy_msg) else (2 if legacy_msg else 0),
                })()

            if loop_status.level == "circuit_breaker":
                self.execution_recorder.set_phase("RECOVER")
                # Policy blocks and pure command timeouts never corrupted edited
                # files themselves, so preserve the user/agent workspace changes.
                preserve_workspace = getattr(loop_status, "reason", "") in {
                    "policy_block",
                    "repeated_timeout",
                }
                restored_commit = None if preserve_workspace else self._restore_shadow_baseline()
                rollback_note = (
                    " No workspace changes were rolled back."
                    if preserve_workspace
                    else (
                        f" Rolled back workspace to shadow-git checkpoint {restored_commit[:8]}."
                        if restored_commit
                        else " No shadow-git checkpoint rollback was required/available."
                    )
                )
                self.interruption_type = InterruptionType.EXECUTION_INTERRUPTED
                self.interruption_reason = loop_status.message + rollback_note
                yield AgentEvent.agent_error(
                    loop_status.message + rollback_note,
                    details={
                        "circuit_breaker": True,
                        "reason": loop_status.reason,
                        "repeat_count": loop_status.repeat_count,
                        "rollback_commit": restored_commit,
                    },
                )
                return

            if loop_status.level == "nudge":
                loop_prompt = create_loop_breaker_prompt(loop_status.message)
                self.session.context_manager.add_user_message(loop_prompt)
                continue
    
    async def __aenter__(self) -> Agent:
        await self.session.initialize(progress=self.progress_callback)
        if self._resume:
            self.resumed = self.session.resume(self._resume)
        elif not self._is_subagent and self.session is not None and hasattr(self.session, "isolate_fresh_task"):
            self.session.isolate_fresh_task(
                "New session: previous workspace task continuation state was cleared."
            )
        return self
    
    async def __aexit__(
            self, 
            exc_type, 
            exc_val, 
            exc_tb
        ) -> None:

        if self.session:
            self.session.cancel_pending_user_inputs("Agent session closing.")
            self.session.cancel_pending_plan_reviews("Agent session closing.")
            self.session.cancel_pending_mcp_auths("Agent session closing.")
            mcp_task = getattr(self.session, "_mcp_init_task", None)
            if mcp_task is not None and not mcp_task.done():
                mcp_task.cancel()
                try:
                    await mcp_task
                except (asyncio.CancelledError, Exception):
                    pass
            try:
                if self.session.client:
                    await self.session.client.close()
            finally:
                try:
                    if getattr(self.session, "browser_manager", None):
                        await self.session.browser_manager.shutdown()
                finally:
                    try:
                        if self.session.mcp_manager:
                            await self.session.mcp_manager.shutdown()
                    finally:
                        try:
                            from tools.core.persistent_terminal import get_terminal_manager

                            await get_terminal_manager().stop_all()
                        except Exception:
                            pass
                        try:
                            if getattr(self.session, "tool_registry", None) is not None:
                                self.session.tool_registry.lsp_manager.shutdown()
                        except Exception:
                            pass
                        self.session = None # Close session, everything else will be garbage collected
