"""Transport-agnostic application service wrapping KRYTH's Python agent engine.

Both the OpenTUI terminal client and the Vulcan Code desktop frontend talk to
this exact service via structured JSON events and commands.
"""

from __future__ import annotations

import asyncio
from collections import deque
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Awaitable, Callable
import uuid


def _parse_browser_element_attachments(raw_attachments: Any) -> list[dict[str, Any]]:
    """Validate browser DOM element attachments picked in the desktop browser.

    Accepted shape: ``{"browser_elements": [...]}`` or a list of element objects.
    Entries without a selector/ref and a tag are dropped safely.
    """
    raw_elements = raw_attachments
    if isinstance(raw_attachments, dict):
        raw_elements = raw_attachments.get("browser_elements") or []
    elements: list[dict[str, Any]] = []
    if not isinstance(raw_elements, list):
        return elements
    for item in raw_elements:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in (None, "browser_element"):
            continue
        selector = str(item.get("selector") or "").strip()
        ref = str(item.get("ref") or "").strip()
        tag = str(item.get("tag") or "").strip()
        if not tag or not (selector or ref):
            continue
        bounds = item.get("bounds")
        clean_bounds = (
            {
                k: bounds.get(k)
                for k in ("x", "y", "width", "height")
                if isinstance(bounds.get(k), (int, float))
            }
            if isinstance(bounds, dict)
            else {}
        )
        attrs = item.get("attributes")
        clean_attrs = (
            {str(k): str(v)[:200] for k, v in list(attrs.items())[:16]}
            if isinstance(attrs, dict)
            else {}
        )
        elements.append(
            {
                "ref": ref or None,
                "selector": selector[:1000],
                "tag": tag[:64],
                "role": str(item.get("role") or "")[:64] or None,
                "text": str(item.get("text") or "")[:400] or None,
                "accessible_name": str(item.get("accessible_name") or "")[:400] or None,
                "bounds": clean_bounds,
                "url": str(item.get("url") or "")[:2000] or None,
                "attributes": clean_attrs,
            }
        )
    return elements

from agent.events import AgentEvent, AgentEventType
from agent.store import SessionMeta, SessionStore
from config.config import ApprovalPolicy, Config, ExecutionMode
from config.loader import get_config_dir, load_config, save_model_name
from config.setup_wizard import SetupWizard
from context.compaction import ChatCompactor
from tools.base import InterruptionType, ToolConfirmation
from tools.browser.url_normalize import sanitize_url_for_log
from utils.paths import display_path_relative_to_cwd
from utils.text import estimate_request_tokens

logger = logging.getLogger(__name__)

# The Agent dependency graph (tools, MCP, browser, provider clients) is heavy.
# Keep a module-level slot for tests to patch, but import it lazily at first use.
Agent: Any = None


def _load_agent_class() -> Any:
    global Agent
    if Agent is None:
        from agent.agent import Agent as _Agent

        Agent = _Agent
    return Agent


def _resolve_workspace_root(target: Path) -> Path:
    """Climb to the Git/.kryth workspace root so a subfolder never becomes its own project."""
    resolved = target.resolve()
    for marker in (".git", ".kryth"):
        cur = resolved
        while True:
            if (cur / marker).exists():
                return cur
            if cur.parent == cur:
                break
            cur = cur.parent
    return resolved


# First path component (directly below the filesystem root) that must never
# become a project root. Mirrors `is_system_workspace_root` in the desktop
# Rust shell (`apps/desktop/src-tauri/src/workspace/mod.rs`) so the picker,
# the engine, and the file APIs all agree on the same boundary.
_PROTECTED_PROJECT_ROOTS = frozenset(
    {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "system32",
        "syswow64",
        "users",
        "recovery",
        "boot",
        "perflogs",
        "$recycle.bin",
        "system volume information",
        "etc",
        "usr",
        "var",
        "bin",
        "sbin",
        "lib",
        "root",
        "dev",
        "proc",
        "sys",
        "opt",
    }
)


def is_system_workspace_root(path: Path) -> bool:
    """True when `path` is a filesystem/system root that can never be a project.

    A bare drive root (`C:\\`), a protected system directory (`C:\\Windows`,
    `C:\\Users`, `/etc`, ...) or anything that fails to resolve is rejected.
    Folders *inside* those roots (a user home, a temp project) remain valid.
    """
    try:
        text = str(path.resolve()).replace("/", "\\")
    except OSError:
        return False
    # Strip the Windows `\\?\` long-path prefix `Path.resolve()` may add.
    if text.startswith("\\\\?\\"):
        text = text[4:]
    parts = [part for part in text.split("\\") if part]
    if not parts:
        return True
    is_drive_root = parts[0].endswith(":")
    # A bare drive root (`C:\`) is a filesystem root, never a project.
    if is_drive_root and len(parts) == 1:
        return True
    # Only the protected root itself is sensitive; a project beneath it is not.
    root_depth = len(parts) - 1 if is_drive_root else len(parts)
    if root_depth != 1:
        return False
    first = parts[1 if is_drive_root else 0].lower()
    return first in _PROTECTED_PROJECT_ROOTS

from kryth.bridge.protocol import (
    PROTOCOL_VERSION,
    BridgeEvent,
    CommandRequest,
    FileDiffAttachment,
    TerminalOutputAttachment,
    is_compatible_protocol,
    make_event,
    utc_now_iso,
)

EmitFn = Callable[[BridgeEvent], Awaitable[None]]

MODE_MAP: dict[str, ExecutionMode] = {
    "auto": ExecutionMode.AUTO,
    "fast": ExecutionMode.AUTO,
    "turbo": ExecutionMode.AUTO,
    "manual": ExecutionMode.MANUAL,
    "plan": ExecutionMode.PLAN,
    "planning": ExecutionMode.PLAN,
    "accept-edits": ExecutionMode.ACCEPT_EDITS,
    "accept_edits": ExecutionMode.ACCEPT_EDITS,
}

POLICY_MAP: dict[str, ApprovalPolicy] = {
    "on_request": ApprovalPolicy.ON_REQUEST,
    "request_review": ApprovalPolicy.ON_REQUEST,
    "on_fail": ApprovalPolicy.ON_FAIL,
    "auto": ApprovalPolicy.AUTO,
    "auto_edit": ApprovalPolicy.AUTO_EDIT,
    "default": ApprovalPolicy.AUTO_EDIT,
    "never": ApprovalPolicy.NEVER,
    "yolo": ApprovalPolicy.YOLO,
    "turbo": ApprovalPolicy.YOLO,
}


class KrythService:
    """Single-session application service over Agent, Session, and ApprovalManager."""

    def __init__(
        self,
        config: Config,
        emit: EmitFn,
        *,
        resume: str | None = None,
        upgrade_notice: str | None = None,
        service_epoch: str | None = None,
        started_at: str | None = None,
    ) -> None:
        self.config = config
        self._emit_raw = emit
        self._resume = resume
        self._upgrade_notice = upgrade_notice
        self.service_epoch: str = service_epoch or uuid.uuid4().hex
        self.started_at: str = started_at or utc_now_iso()
        self._seq = 0

        self._agent: Agent | None = None
        self._turn_task: asyncio.Task[None] | None = None
        self._warmup_watch_task: asyncio.Task[None] | None = None
        self._shutting_down = False


        self._active_call_id: str | None = None
        self._active_tool_name: str | None = None
        self._call_arguments: dict[str, dict[str, Any]] = {}
        self._startup_steps: list[dict[str, Any]] = []

        self._context_tokens = 0
        self._context_state: str | None = None
        self._turn_tokens = 0
        self._last_turn_tokens = 0
        self._plan_snapshot: dict[str, Any] = {}

        self._files_inspected: set[str] = set()
        self._files_modified: set[str] = set()
        self._patch_files_modified = 0
        self._tests_passed: tuple[int, int] | None = None

        self._agent_state = "idle"
        self._listed_sessions: list[SessionMeta] = []

        self._emit_lock = asyncio.Lock()
        self._session_lock = asyncio.Lock()
        self._event_history: deque[BridgeEvent] = deque(maxlen=500)
        self._progress_queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
        self._progress_drain_task: asyncio.Task[None] | None = None
        self._user_input_call_map: dict[str, str] = {}

        self._max_pending_browser_actions = 5
        self._pending_browser_actions: dict[str, asyncio.Future[Any]] = {}
        self._pending_browser_count = 0
        self._pending_browser_sessions: dict[str, asyncio.Future[Any]] = {}
        self._desktop_browser_host = False
        self._browser_ready_lock = asyncio.Lock()
        self._metadata_refresh_tasks: set[asyncio.Task[Any]] = set()
        self._attachment_registry: Any = None
        self._last_attachment_manifest: list[dict[str, Any]] = []

        # Track the active browser tab from frontend events
        self._current_browser_tab_id: str | None = None
        self._browser_tabs: list[dict[str, Any]] = []

        # Authoritative active-tab registry: tab_id -> (target_id, session_id, generation)
        # This is the single source of truth for which CDP session to use for browser commands.
        self._active_tab_registry: dict[str, tuple[str, str, int]] = {}
        self._active_tab_generation: int = 0
        self._active_tab_lock = asyncio.Lock()

        # Timeline cycle tracking for the Antigravity-style activity view.
        self._cycle_counter = 0
        self._cycle_id: str | None = None
        self._cycle_phase: str | None = None
        self._cycle_files: dict[str, dict[str, Any]] = {}
        self._turn_text_buffer = ""
        self._last_completed_text = ""
        self._assistant_final_emitted = False
        self._mcp_auth_tasks: set[asyncio.Task[Any]] = set()
        self._browser_mode: str = "normal"
        self._browser_paused: bool = False
        self._browser_target: str = "internal"
        self._browser_manager: Any = None
        self._browser_engine: Any = None
        self._browser_engine_lock = asyncio.Lock()
        self._cdp_ws_url: str | None = None
        self._onboarding_completed: bool = False

    async def emit(
        self,
        event_type: str,
        data: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
    ) -> None:
        async with self._emit_lock:
            self._seq += 1
            event = make_event(event_type, data, seq=self._seq, request_id=request_id)
            self._event_history.append(event)
            await self._emit_raw(event)

    def events_since(self, last_seq: int) -> list[BridgeEvent]:
        """Return buffered events with seq > last_seq in monotonic order."""
        return [ev for ev in self._event_history if ev.seq > last_seq]

    async def _drain_progress_queue(self) -> None:
        while True:
            item = await self._progress_queue.get()
            try:
                if item is None:
                    return
                event_type, data = item
                await self.emit(event_type, data)
            finally:
                self._progress_queue.task_done()

    async def _flush_progress(self) -> None:
        if self._progress_drain_task is not None and not self._progress_drain_task.done():
            await self._progress_queue.join()

    async def start(self) -> None:
        """Initialize the Agent session and emit session_ready."""
        started = time.perf_counter()
        if self._progress_drain_task is None or self._progress_drain_task.done():
            self._progress_drain_task = asyncio.create_task(self._drain_progress_queue())
        await self._open_agent(resume=self._resume)
        logger.info("startup.timing agent_open_ms=%.1f", (time.perf_counter() - started) * 1000)
        await self._flush_progress()
        await self.emit("session_ready", self._build_state_snapshot())
        self._schedule_warmup_watch()

    def _schedule_warmup_watch(self) -> None:
        if self._agent is None or self._agent.session is None:
            return
        warmup = getattr(self._agent.session, "wait_for_warmup", None)
        if not callable(warmup):
            return
        if self._warmup_watch_task and not self._warmup_watch_task.done():
            self._warmup_watch_task.cancel()
        self._warmup_watch_task = asyncio.create_task(self._after_warmup(warmup))

    async def _after_warmup(self, warmup: Awaitable[Any]) -> None:
        started = time.perf_counter()
        try:
            await warmup()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("Session warmup failed", exc_info=True)
        if self._shutting_down or self._agent is None:
            return
        logger.info("startup.timing warmup_done_ms=%.1f", (time.perf_counter() - started) * 1000)
        self._sync_plan_from_agent()
        await self.emit("state_snapshot", self._build_state_snapshot())

    async def _open_agent(self, *, resume: str | None = None) -> None:
        def sync_progress(chunk: str) -> None:
            if not chunk or not chunk.strip():
                return
            if self._active_call_id is not None:
                self._progress_queue.put_nowait(
                    (
                        "tool_progress",
                        {
                            "call_id": self._active_call_id,
                            "name": self._active_tool_name or "unknown",
                            "chunk": chunk,
                        },
                    )
                )
            else:
                self._startup_steps.append(
                    {"id": f"boot-{len(self._startup_steps) + 1}", "label": chunk.strip(), "status": "completed"}
                )
                self._progress_queue.put_nowait(
                    ("notice", {"level": "info", "message": chunk.strip()})
                )

        agent_cls = _load_agent_class()
        agent = agent_cls(
            self.config,
            progress_callback=sync_progress,
            user_input_callback=self._emit_user_input_required,
            resume=resume,
        )
        await agent.__aenter__()
        self._agent = agent
        # The desktop user explicitly opened this workspace and submitted a
        # prompt; do not interrupt routine work to re-confirm empty/new folders.
        if agent.session is not None and hasattr(agent.session, "workspace_confirmed"):
            agent.session.workspace_confirmed = True
        # KRYTH Desktop owns the managed Patchright browser. The external
        # extension setup tools (bsk + Chrome/Edge extension) have no job here:
        # calling browser_setup only starts an unused daemon and can stall the
        # turn. Remove them so the agent always uses the managed `browser` tool.
        registry = getattr(agent.session, "tool_registry", None)
        if registry is not None:
            for external_tool in ("browser_setup", "browser_execute_plan"):
                if registry.get(external_tool) is not None:
                    registry.unregister(external_tool)
        self._sync_plan_from_agent()
        self._wire_browser_dispatcher()

    def _wire_browser_dispatcher(self) -> None:
        """Connect InternalBrowserTool's dispatcher to the bridge-backed handler.

        Without this the browser tool's ``_dispatcher`` stays ``None`` and every
        action fails with ``the KRYTH browser ... is not connected``.
        """
        if self._agent is None or self._agent.session is None:
            return
        tool = self._agent.session.tool_registry.get("browser")
        if tool is not None and hasattr(tool, "set_dispatcher"):
            tool.set_dispatcher(self._dispatch_browser_action)
        # Route autonomous browser permission prompts through the bridge so
        # the user can approve, reject, or cancel them from the UI.
        session = self._agent.session
        permission_manager = getattr(session, "browser_permission_manager", None)
        if permission_manager is not None and hasattr(permission_manager, "set_confirmation_callback"):
            permission_manager.set_confirmation_callback(self._browser_confirm_permission)

    async def close(self) -> None:
        """Cancel active turn, checkpoint, and close Agent."""
        self._shutting_down = True
        self._revoke_task_authorizations()
        if self._warmup_watch_task and not self._warmup_watch_task.done():
            self._warmup_watch_task.cancel()
        turn_task = self._turn_task
        if turn_task and not turn_task.done():
            turn_task.cancel()
        await self._cancel_pending_user_inputs("Service closed.")
        await self._cancel_pending_mcp_auths("Service closed.")
        for auth_task in list(self._mcp_auth_tasks):
            if not auth_task.done():
                auth_task.cancel()
        for meta_task in list(getattr(self, "_metadata_refresh_tasks", set())):
            if not meta_task.done():
                meta_task.cancel()
        registry = getattr(self, "_attachment_registry", None)
        if registry is not None:
            try:
                registry.release_all()
            except Exception:
                pass
            self._attachment_registry = None
        if turn_task:
            try:
                await turn_task
            except (asyncio.CancelledError, Exception):
                pass

        await self._flush_progress()
        if self._progress_drain_task and not self._progress_drain_task.done():
            self._progress_queue.put_nowait(None)
            try:
                await self._progress_drain_task
            except Exception:
                pass

        saved = False
        if self._agent is not None:
            try:
                session = self._agent.session
                if session and session.turns:
                    cp = session.save_checkpoint()
                    saved = cp is not None or session.store.exists(session.session_id)
            except Exception:
                pass
            session_id = self._agent.session.session_id if self._agent.session else ""
            await self._agent.__aexit__(None, None, None)
            self._agent = None
        else:
            session_id = ""

        engine = getattr(self, "_browser_engine", None)
        if engine is not None:
            try:
                await engine.shutdown()
            except Exception:
                pass
            self._browser_engine = None

        await self.emit("shutdown_ack", {"session_id": session_id, "saved": saved})

    def _sync_plan_from_agent(self) -> None:
        if self._agent is None or self._agent.session is None:
            self._plan_snapshot = {}
            return
        plan_tool = self._agent.session.tool_registry.get("plan")
        if plan_tool is not None and hasattr(plan_tool, "_snapshot"):
            try:
                self._plan_snapshot = dict(plan_tool._snapshot())
                return
            except Exception:
                pass
        self._plan_snapshot = {}

    def _history_preview(self, limit: int = 24) -> list[dict[str, Any]]:
        if self._agent is None or self._agent.session is None:
            return []
        cm = self._agent.session.context_manager
        if cm is None:
            return []
        items: list[dict[str, Any]] = []
        shown = [m for m in cm.history if m.role in {"user", "assistant"}]
        for msg in shown[-limit:]:
            items.append(
                {
                    "role": msg.role,
                    "content": msg.content or "",
                    "tool_calls": [
                        tc.get("function", {}).get("name", "tool")
                        for tc in (msg.tool_calls or [])
                    ],
                    "reasoning": getattr(msg, "reasoning", "") or "",
                }
            )
        return items

    def _build_state_snapshot(self) -> dict[str, Any]:
        agent = self._agent
        session = agent.session if agent else None
        context = session.project_context if session else None
        git_branch = context.git_branch if context else None
        provider = self.config.providers.active_name or ""
        context_window = self.config.effective_context_window
        utilization = (
            min(self._context_tokens / context_window, 1.0)
            if context_window and self._context_tokens
            else 0.0
        )
        pending_user_inputs = (
            list(session.pending_user_input_payloads.values())
            if session is not None and hasattr(session, "pending_user_input_payloads")
            else []
        )
        pending_mcp_auths = (
            list(session.pending_mcp_auth_payloads.values())
            if session is not None and hasattr(session, "pending_mcp_auth_payloads")
            else []
        )
        in_flight_tool_calls: list[dict[str, Any]] = []
        if self._active_call_id:
            in_flight_tool_calls.append(
                {
                    "call_id": self._active_call_id,
                    "name": self._active_tool_name or "unknown",
                    "arguments": self._call_arguments.get(self._active_call_id, {}),
                }
            )

        return {
            "session_id": session.session_id if session else "",
            "short_id": session.short_id if session else "",
            "title": session.title if session else "",
            "cwd": str(self.config.cwd),
            "workspace_name": self.config.cwd.name or str(self.config.cwd),
            "git_branch": git_branch,
            "model": self.config.model_name,
            "provider": provider,
            "execution_mode": self.config.execution_mode.value,
            "execution_mode_label": self.config.execution_mode.label,
            "execution_mode_summary": self.config.execution_mode.summary,
            "approval_policy": self.config.approval.value,
            "approval_policy_label": self.config.approval.label,
            "approval_policy_summary": self.config.approval.summary,
            "approval_policy_risk": self.config.approval.risk,
            "context_window": context_window,
            "context_tokens": self._context_tokens,
            "context_utilization": utilization,
            "context_state": self._context_state,
            "turn_tokens": self._turn_tokens or self._last_turn_tokens,
            "reasoning": {
                "enabled": self.config.reasoning.enabled,
                "visible": self.config.reasoning.visible,
                "effort": self.config.reasoning.effort,
                "max_tokens": self.config.reasoning.max_tokens,
            },
            "turns": session.turns if session else 0,
            "message_count": (
                session.context_manager.message_count
                if session and session.context_manager
                else 0
            ),
            "resumed": agent.resumed is not None if agent else False,
            "requested_resume": self._resume,
            "history_preview": self._history_preview(),
            "plan": self._plan_snapshot,
            "agent_state": self._agent_state,
            "pending_user_inputs": pending_user_inputs,
            "pending_mcp_auths": pending_mcp_auths,
            "in_flight_tool_calls": in_flight_tool_calls,
            "seq": self._seq,
            "service_epoch": self.service_epoch,
            "started_at": self.started_at,
            "pid": os.getpid(),
            "protocol_version": PROTOCOL_VERSION,
            "upgrade_notice": self._upgrade_notice,
        }

    def _build_session_snapshot(self) -> dict[str, Any]:
        """Backward-compatible alias for the rehydratable session snapshot."""
        return self._build_state_snapshot()

    def startup_snapshot(self) -> dict[str, Any]:
        """Return Vulcan-compatible startup readiness projection without exposing tokens."""
        ready = self._agent is not None and not self._shutting_down
        phase = "ready" if ready else ("stopping" if self._shutting_down else "bootstrapping")
        steps = list(self._startup_steps)
        if not steps:
            steps = [
                {
                    "id": "kryth-agent",
                    "label": "Initializing KRYTH Python engine",
                    "status": "completed" if ready else "running",
                }
            ]
        return {
            "ready": ready,
            "phase": phase,
            "serviceEpoch": self.service_epoch,
            "startedAt": self.started_at,
            "steps": steps,
        }

    def _tool_kind(self, tool_name: str) -> str | None:
        if self._agent is None or self._agent.session is None:
            return None
        tool = self._agent.session.tool_registry.get(tool_name)
        return tool.kind.value if tool else None

    def _relativise(self, arguments: dict[str, Any]) -> dict[str, Any]:
        display_args = dict(arguments)
        for key in ("path", "cwd"):
            value = display_args.get(key)
            if isinstance(value, str) and self.config.cwd:
                display_args[key] = str(
                    display_path_relative_to_cwd(value, self.config.cwd)
                )
        return display_args

    async def handle_command(self, cmd: CommandRequest) -> bool:
        """Handle one CommandRequest. Returns False if service should shut down."""
        t = cmd.type
        p = cmd.payload
        rid = cmd.id

        try:
            if t == "initialize":
                req_proto = p.get("protocol_version")
                if req_proto is not None and not is_compatible_protocol(str(req_proto)):
                    await self.emit(
                        "command_result",
                        {
                            "command": t,
                            "ok": False,
                            "message": (
                                f"Incompatible protocol version '{req_proto}'. "
                                f"Supported: {PROTOCOL_VERSION}."
                            ),
                        },
                        request_id=rid,
                    )
                    return True
                await self.emit(
                    "command_result",
                    {
                        "command": t,
                        "ok": True,
                        "data": {
                            **self._build_state_snapshot(),
                            "capabilities": {
                                "streaming": True,
                                "plans": True,
                                "checkpoints": True,
                                "reconnect_replay": True,
                                "session_history_pagination": True,
                                "diff_attachments": True,
                                "terminal_attachments": True,
                            },
                        },
                    },
                    request_id=rid,
                )
                return True

            if t == "reconnect":
                last_seq = int(p.get("last_seq") or 0)
                raw_client_epoch = p.get("service_epoch")
                client_epoch = str(raw_client_epoch).strip() if raw_client_epoch else None
                epoch_changed = bool(client_epoch and client_epoch != self.service_epoch)
                missed = [] if epoch_changed else [ev.to_dict() for ev in self.events_since(last_seq)]
                await self.emit(
                    "command_result",
                    {
                        "command": t,
                        "ok": True,
                        "data": {
                            "service_epoch": self.service_epoch,
                            "client_epoch": client_epoch,
                            "rehydrate_required": epoch_changed,
                            "snapshot": self._build_state_snapshot(),
                            "missed_events": missed,
                        },
                    },
                    request_id=rid,
                )
                return True

            if t in {"get_session_history", "session_history"}:
                await self._handle_get_session_history(p, rid)
                return True

            if t == "get_state":
                await self.emit(
                    "state_snapshot",
                    self._build_state_snapshot(),
                    request_id=rid,
                )
                return True

            if t in {"submit_prompt", "send_message"}:
                await self._handle_submit_prompt(p, rid)
                return True

            if t == "attachment.begin":
                await self._handle_attachment_begin(p, rid)
                return True

            if t == "attachment.chunk":
                await self._handle_attachment_chunk(p, rid)
                return True

            if t == "attachment.finish":
                await self._handle_attachment_finish(p, rid)
                return True

            if t == "attachment.abort":
                await self._handle_attachment_abort(p, rid)
                return True

            if t == "attachment.release":
                await self._handle_attachment_release(p, rid)
                return True

            if t == "attachment.status":
                await self._handle_attachment_status(p, rid)
                return True

            if t in {"interrupt", "agent_cancel"}:
                await self._handle_interrupt(rid)
                return True

            if t == "submit_user_input":
                await self._handle_submit_user_input(p, rid)
                return True

            if t == "browser_action_response":
                await self._handle_browser_action_response(p, rid)
                return True

            if t == "browser:tabs-updated":
                await self._handle_browser_tabs_updated(p, rid)
                return True

            if t == "register_browser_host":
                self._desktop_browser_host = bool(p.get("available", True))
                await self.emit(
                    "command_result",
                    {
                        "command": t,
                        "ok": True,
                        "data": {"available": self._desktop_browser_host},
                    },
                    request_id=rid,
                )
                return True

            if t == "browser_session_response":
                await self._handle_browser_session_response(p, rid)
                return True

            if t == "set_mode":
                await self._handle_set_mode(p, rid)
                return True

            if t == "set_model":
                await self._handle_set_model(p, rid)
                return True

            if t == "set_provider":
                await self._handle_set_provider(p, rid)
                return True

            if t == "set_thinking":
                await self._handle_set_thinking(p, rid)
                return True

            if t == "set_cwd":
                await self._handle_set_cwd(p, rid)
                return True

            if t == "browser_action":
                await self._handle_browser_action(p, rid)
                return True

            if t == "list_sessions":
                await self._handle_list_sessions(p, rid)
                return True

            if t in {"resume_session", "switch_session"}:
                await self._handle_resume_session(p, rid)
                return True

            if t == "delete_session":
                await self._handle_delete_session(p, rid)
                return True

            if t in {"clear_session", "create_session"}:
                await self._handle_clear_session(rid)
                return True

            if t == "list_checkpoints":
                await self._handle_list_checkpoints(rid)
                return True

            if t == "save_checkpoint":
                await self._handle_save_checkpoint(p, rid)
                return True

            if t == "rewind_checkpoint":
                await self._handle_rewind_checkpoint(p, rid)
                return True

            if t == "compact_context":
                await self._handle_compact_context(p, rid)
                return True

            if t == "list_tools":
                await self._handle_list_tools(rid)
                return True

            if t == "list_mcp":
                await self._handle_list_mcp(rid)
                return True

            if t == "mcp.catalog.search":
                await self._handle_mcp_catalog_search(p, rid)
                return True

            if t == "mcp.catalog.refresh":
                await self._handle_mcp_catalog_refresh(p, rid)
                return True

            if t in {"start_mcp_auth", "save_mcp_token", "logout_mcp", "cancel_mcp_auth"}:
                await self._handle_mcp_auth_command(t, p, rid)
                return True

            if t == "list_providers":
                await self._handle_list_providers(rid)
                return True

            if t == "provider.list":
                await self._handle_provider_list(rid)
                return True

            if t == "provider.saveKey":
                await self._handle_provider_save_key(p, rid)
                return True

            if t in {"provider.testConnection", "provider.test"}:
                await self._handle_provider_test_connection(p, rid, command=t)
                return True

            if t in {"provider.setModelEnabled", "provider.toggleModel"}:
                await self._handle_provider_set_model_enabled(p, rid, command=t)
                return True

            if t == "provider.removeCustomModel":
                await self._handle_provider_remove_custom_model(p, rid, command=t)
                return True

            if t == "provider.setActive":
                await self._handle_provider_set_active(p, rid)
                return True

            if t == "provider.refreshModels":
                await self._handle_provider_refresh_models(p, rid)
                return True

            if t == "provider.toggleProvider":
                await self._handle_provider_toggle_provider(p, rid)
                return True

            if t == "provider.setAutoEnable":
                await self._handle_provider_set_auto_enable(p, rid)
                return True

            if t == "provider.addCustomModel":
                await self._handle_provider_add_custom_model(p, rid)
                return True

            if t == "fetch_models":
                await self._handle_fetch_models(p, rid)
                return True

            if t == "get_config":
                await self._handle_get_config(rid)
                return True

            if t == "get_stats":
                await self._handle_get_stats(rid)
                return True

            if t == "get_doctor":
                await self._handle_get_doctor(rid)
                return True

            if t == "plan_review_response":
                await self._handle_plan_review_response(p, rid)
                return True

            if t == "set_browser_mode":
                await self._handle_set_browser_mode(p, rid)
                return True

            if t == "set_browser_paused":
                await self._handle_set_browser_paused(p, rid)
                return True

            if t == "set_browser_target":
                await self._handle_set_browser_target(p, rid)
                return True

            if t == "set_browser_extension_config":
                await self._handle_set_browser_extension_config(p, rid)
                return True

            if t == "get_browser_extension_status":
                await self._handle_get_browser_extension_status(rid)
                return True

            if t in {"cancel_browser_task", "pause_browser_task", "resume_browser_task"}:
                await self._handle_browser_task_control(t, p, rid)
                return True

            if t == "remove_provider":
                await self._handle_remove_provider(p, rid)
                return True

            if t == "test_connection":
                await self._handle_test_connection(p, rid)
                return True

            if t == "get_onboarding_state":
                await self._handle_get_onboarding_state(rid)
                return True

            if t == "complete_onboarding":
                await self._handle_complete_onboarding(rid)
                return True

            if t == "list_skills":
                await self._handle_list_skills(rid, payload=p)
                return True

            if t == "reload_skills":
                await self._handle_list_skills(rid, payload={**p, "force": True})
                return True

            if t == "toggle_skill":
                await self._handle_toggle_skill(p, rid)
                return True

            if t == "install_skill":
                await self._handle_install_skill(p, rid)
                return True

            if t == "remove_skill":
                await self._handle_remove_skill(p, rid)
                return True

            if t == "create_skill":
                await self._handle_create_skill(p, rid)
                return True

            if t == "get_skill_detail":
                await self._handle_get_skill_detail(p, rid)
                return True

            if t == "inspect_skill_link":
                await self._handle_inspect_skill_link(p, rid)
                return True

            if t == "rename_session":
                await self._handle_rename_session(p, rid)
                return True

            if t == "diff_checkpoint":
                await self._handle_diff_checkpoint(p, rid)
                return True

            if t == "add_mcp":
                await self._handle_add_mcp(p, rid)
                return True

            if t == "update_mcp":
                await self._handle_update_mcp(p, rid)
                return True

            if t == "remove_mcp":
                await self._handle_remove_mcp(p, rid)
                return True

            if t == "toggle_mcp":
                await self._handle_toggle_mcp(p, rid)
                return True

            if t == "connect_mcp":
                await self._handle_toggle_mcp({**p, "enabled": True}, rid)
                return True

            if t == "test_mcp":
                await self._handle_test_mcp(p, rid)
                return True

            if t == "disconnect_mcp":
                await self._handle_disconnect_mcp(p, rid)
                return True

            if t == "set_mcp_pool_config":
                await self._handle_set_mcp_pool_config(p, rid)
                return True

            if t == "list_memories":
                await self._handle_list_memories(p, rid)
                return True

            if t == "search_memories":
                await self._handle_search_memories(p, rid)
                return True

            if t == "delete_memory":
                await self._handle_delete_memory(p, rid)
                return True

            if t == "shutdown":
                await self.emit(
                    "command_result",
                    {"command": t, "ok": True},
                    request_id=rid,
                )
                return False

            await self.emit(
                "command_result",
                {"command": t, "ok": False, "message": f"Unknown command: {t}"},
                request_id=rid,
            )
            return True
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": t, "ok": False, "message": f"{type(exc).__name__}: {exc}"},
                request_id=rid,
            )
            return True

    def _get_attachment_registry(self) -> Any:
        from kryth.bridge.attachments import AttachmentRegistry

        if self._attachment_registry is None:
            self._attachment_registry = AttachmentRegistry()
        return self._attachment_registry

    async def _resolve_attachment_context(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        att_type = str(entry.get("type") or "")
        source = str(entry.get("sourceId") or "")
        if att_type == "browser_tab":
            info: dict[str, Any] = {"tabId": source}
            for key in ("url", "title", "snapshot"):
                value = entry.get(key)
                if value:
                    info["text" if key == "snapshot" else key] = str(value)[:1500]
            return info
        if att_type == "memory":
            try:
                memory_id = int(source)
            except (TypeError, ValueError):
                return {"error": "Invalid memory reference."}

            def lookup_memory() -> dict[str, Any] | None:
                from tools.memory.store import PersistentMemoryStore

                store = PersistentMemoryStore(self.config.cwd)
                for item in store.search("", 1000):
                    try:
                        if int(item.get("id") or 0) == memory_id:
                            return item
                    except (TypeError, ValueError):
                        continue
                return None

            item = await asyncio.to_thread(lookup_memory)
            if not item:
                return {"error": "Memory record not found."}
            return {
                "id": item.get("id"),
                "tags": item.get("tags") or "",
                "text": str(item.get("text") or "")[:1500],
            }
        if att_type == "skill":
            def lookup_skill() -> dict[str, Any] | None:
                payload = self._collect_skills_payload()
                key = source.strip().lower()
                for skill in payload.get("skills", []):
                    keys = {
                        str(skill.get("name") or "").lower(),
                        str(skill.get("slug") or "").lower(),
                        str(skill.get("id") or "").lower(),
                    }
                    if key and key in keys:
                        return skill
                return None

            skill = await asyncio.to_thread(lookup_skill)
            if not skill:
                return {"error": "Skill identifier not found."}
            return {
                "name": skill.get("name") or source,
                "description": skill.get("description") or "",
                "scope": skill.get("scope") or "",
                "enabled": skill.get("enabled"),
            }
        if att_type == "mcp":
            server = self.config.mcp_servers.get(source)
            if server is None:
                for name, candidate in self.config.mcp_servers.items():
                    if name.lower() == source.lower():
                        server = candidate
                        break
            if server is None:
                return {"error": "MCP server not found."}
            return {
                "name": source,
                "transport": getattr(server, "transport", ""),
                "enabled": getattr(server, "enabled", True),
                "description": "MCP server registered in KRYTH.",
            }
        return None

    async def _handle_attachment_begin(self, payload: dict[str, Any], rid: str | None) -> None:
        from kryth.bridge.attachments import AttachmentError

        try:
            registry = self._get_attachment_registry()
            record = await asyncio.to_thread(
                registry.begin,
                str(payload.get("attachmentId") or payload.get("attachment_id") or ""),
                str(payload.get("name") or payload.get("label") or "attachment"),
                str(payload.get("mimeType") or payload.get("mime_type") or ""),
                int(payload.get("sizeBytes", payload.get("size_bytes", 0)) or 0),
                payload.get("checksum") or payload.get("expectedChecksum"),
            )
        except (AttachmentError, TypeError, ValueError) as exc:
            await self.emit(
                "command_result",
                {"command": "attachment.begin", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit("attachment_status", record)
        await self.emit(
            "command_result",
            {"command": "attachment.begin", "ok": True, "data": {"attachment": record}},
            request_id=rid,
        )

    async def _handle_attachment_chunk(self, payload: dict[str, Any], rid: str | None) -> None:
        from kryth.bridge.attachments import AttachmentError

        try:
            registry = self._get_attachment_registry()
            result = await asyncio.to_thread(
                registry.append_chunk,
                str(payload.get("attachmentId") or payload.get("attachment_id") or payload.get("transferId") or ""),
                int(payload.get("offset", 0)),
                str(payload.get("dataBase64") or payload.get("data_base64") or ""),
            )
        except (AttachmentError, TypeError, ValueError) as exc:
            await self.emit(
                "command_result",
                {"command": "attachment.chunk", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {"command": "attachment.chunk", "ok": True, "data": result},
            request_id=rid,
        )

    async def _handle_attachment_finish(self, payload: dict[str, Any], rid: str | None) -> None:
        from kryth.bridge.attachments import AttachmentError

        try:
            registry = self._get_attachment_registry()
            record = await asyncio.to_thread(
                registry.finish,
                str(payload.get("attachmentId") or payload.get("attachment_id") or payload.get("transferId") or ""),
                payload.get("checksum"),
            )
        except (AttachmentError, TypeError, ValueError) as exc:
            await self.emit(
                "command_result",
                {"command": "attachment.finish", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit("attachment_status", record)
        await self.emit(
            "command_result",
            {"command": "attachment.finish", "ok": True, "data": {"attachment": record}},
            request_id=rid,
        )

    async def _handle_attachment_abort(self, payload: dict[str, Any], rid: str | None) -> None:
        from kryth.bridge.attachments import AttachmentError

        try:
            registry = self._get_attachment_registry()
            attachment_id = str(payload.get("attachmentId") or payload.get("attachment_id") or payload.get("transferId") or "")
            released = await asyncio.to_thread(registry.abort, attachment_id)
        except (AttachmentError, TypeError, ValueError) as exc:
            await self.emit(
                "command_result",
                {"command": "attachment.abort", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit("attachment_status", {"id": attachment_id, "transferStatus": "aborted", "lifecycle": "released"})
        await self.emit(
            "command_result",
            {"command": "attachment.abort", "ok": True, "data": {"attachmentId": attachment_id, "aborted": released}},
            request_id=rid,
        )

    async def _handle_attachment_release(self, payload: dict[str, Any], rid: str | None) -> None:
        from kryth.bridge.attachments import AttachmentError

        try:
            registry = self._get_attachment_registry()
            attachment_id = str(payload.get("attachmentId") or payload.get("attachment_id") or "")
            released = await asyncio.to_thread(registry.release, attachment_id)
        except (AttachmentError, TypeError, ValueError) as exc:
            await self.emit(
                "command_result",
                {"command": "attachment.release", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit("attachment_status", {"id": attachment_id, "lifecycle": "released"})
        await self.emit(
            "command_result",
            {"command": "attachment.release", "ok": True, "data": {"attachmentId": attachment_id, "released": released}},
            request_id=rid,
        )

    async def _handle_attachment_status(self, payload: dict[str, Any], rid: str | None) -> None:
        registry = self._get_attachment_registry()
        raw_ids = payload.get("attachmentIds") or payload.get("attachment_ids") or payload.get("ids")
        ids = [str(item) for item in raw_ids] if isinstance(raw_ids, list) else None
        records = await asyncio.to_thread(registry.list_public, ids)
        await self.emit(
            "command_result",
            {"command": "attachment.status", "ok": True, "data": {"attachments": records}},
            request_id=rid,
        )

    async def _handle_submit_prompt(
        self, message_or_payload: str | dict[str, Any], rid: str | None
    ) -> None:
        async with self._session_lock:
            raw_attachments: Any = None
            if isinstance(message_or_payload, dict):
                text = str(message_or_payload.get("message") or "").strip()
                raw_images = message_or_payload.get("images")
                raw_attachments = message_or_payload.get("attachments")
                internal_context = (
                    message_or_payload.get("internal_context")
                    or message_or_payload.get("element_context")
                    or message_or_payload.get("browser_element_context")
                )
            else:
                text = str(message_or_payload or "").strip()
                raw_images = None
                raw_attachments = None
                internal_context = None

            # Validate browser DOM element attachments picked in the desktop browser.
            from kryth.bridge.attachments import (
                AttachmentError,
                build_attachment_context,
                parse_attachment_manifest,
            )

            browser_elements = _parse_browser_element_attachments(raw_attachments)
            self._last_browser_elements = browser_elements
            attachment_manifest = parse_attachment_manifest(raw_attachments)
            self._last_attachment_manifest = attachment_manifest
            if browser_elements:
                element_block = "\n".join(
                    json.dumps(el, ensure_ascii=False) for el in browser_elements
                )
                ctx_block = (
                    "<browser_element_context>\n"
                    "The user picked these page elements in the desktop browser.\n"
                    f"{element_block}\n"
                    "</browser_element_context>"
                )
                existing = str(internal_context or "").strip()
                internal_context = f"{existing}\n{ctx_block}" if existing else ctx_block

            images: list[dict[str, str]] = []
            if isinstance(raw_images, list):
                for item in raw_images:
                    if isinstance(item, dict):
                        url = item.get("data_url")
                        if isinstance(url, str) and url.startswith("data:image/"):
                            images.append(
                                {
                                    "name": str(item.get("name") or "image"),
                                    "data_url": url,
                                }
                            )

            if not text and not images and not attachment_manifest:
                await self.emit(
                    "command_result",
                    {"command": "submit_prompt", "ok": False, "message": "Empty prompt."},
                    request_id=rid,
                )
                return

            if not text and (images or attachment_manifest):
                text = "Please inspect the attached resource(s)."

            if self._turn_task and not self._turn_task.done():
                await self.emit(
                    "command_result",
                    {
                        "command": "submit_prompt",
                        "ok": False,
                        "message": "A turn is already running. Interrupt it first.",
                    },
                    request_id=rid,
                )
                return

            if self._agent is None:
                await self.emit(
                    "command_result",
                    {
                        "command": "submit_prompt",
                        "ok": False,
                        "message": "Agent session is not initialized.",
                    },
                    request_id=rid,
                )
                return

            # Transfer-validate and process the unified attachment manifest.
            if attachment_manifest:
                try:
                    prepared = await build_attachment_context(
                        attachment_manifest,
                        registry=self._get_attachment_registry(),
                        resolve_context=self._resolve_attachment_context,
                        supports_vision=bool(getattr(self.config.model_capabilities, "supports_vision", True)),
                    )
                except AttachmentError as exc:
                    await self.emit(
                        "command_result",
                        {"command": "submit_prompt", "ok": False, "message": str(exc)},
                        request_id=rid,
                    )
                    return
                except Exception as exc:
                    await self.emit(
                        "command_result",
                        {"command": "submit_prompt", "ok": False, "message": f"Attachment preparation failed: {type(exc).__name__}: {exc}"},
                        request_id=rid,
                    )
                    return
                if prepared["images"]:
                    images.extend(prepared["images"])
                for status in prepared["statuses"]:
                    await self.emit("attachment_status", status)
                if prepared["context"]:
                    existing_ctx = str(internal_context or "").strip()
                    internal_context = f"{existing_ctx}\n{prepared['context']}" if existing_ctx else prepared["context"]

            # Decode base64 document attachments (file picker outside workspace)
            text = _extract_base64_documents(text)

            # Resolve @filename mentions by injecting resolved file contents
            text = _resolve_at_mentions(text, str(self.config.cwd))

            # Keep the user-visible text separate from any internal element context.
            self._pending_display_message = text
            full_text = text
            if internal_context:
                ctx = str(internal_context).strip()
                if ctx:
                    full_text = f"{text}\n\n{ctx}" if text else ctx

            self._turn_task = asyncio.create_task(
                self._execute_turn(full_text, images=images or None)
            )
            await self.emit(
                "command_result",
                {"command": "submit_prompt", "ok": True},
                request_id=rid,
            )

    async def _execute_turn(self, message: str, images: list[dict[str, str]] | None = None) -> None:
        agent = self._agent
        if agent is None:
            return

        self._files_inspected.clear()
        self._files_modified.clear()
        self._patch_files_modified = 0
        self._tests_passed = None
        self._turn_tokens = 0
        self._active_call_id = None
        self._active_tool_name = None
        self._cycle_counter = 0
        self._cycle_id = None
        self._cycle_phase = None
        self._cycle_files = {}
        self._turn_text_buffer = ""
        self._last_completed_text = ""
        self._assistant_final_emitted = False

        # Reset or reload plan state just like legacy Repl._reset_plan()
        self._reset_plan_before_turn(agent)

        self._agent_state = "thinking"
        interrupted = False

        # Opt-in diagnostics: set KRYTH_ASK_DEBUG=1 to record a bounded context-flow
        # trace. Production runs keep this off, and page content is never logged.
        if os.environ.get("KRYTH_ASK_DEBUG") == "1":
            try:
                import json as _json

                diag = {
                    "boundary": "model_context_received",
                    "message_preview": str(message)[:500],
                    "contains_context": "<browser_element_context>" in str(message),
                }
                _diag_path = (
                    Path(__file__).resolve().parents[2]
                    / "benchmarks"
                    / "ui_quality"
                    / "evidence"
                    / "ask_kryth"
                    / "runtime_context_flow.jsonl"
                )
                _diag_path.parent.mkdir(parents=True, exist_ok=True)
                with open(_diag_path, "a", encoding="utf-8") as f:
                    f.write(_json.dumps(diag) + "\n")
                    f.flush()
            except Exception:
                pass

        try:
            turn_iter = agent.run(message, images=images) if images else agent.run(message)
            async for event in turn_iter:
                await self._forward_agent_event(event)
        except asyncio.CancelledError:
            interrupted = True
            self._agent_state = "idle"
            self._active_call_id = None
            self._active_tool_name = None
            await self.emit(
                "agent_end",
                {
                    "response": None,
                    "usage": None,
                    "execution_status": "TASK_PARTIAL",
                    "task_checkpoint": (
                        agent.session.development_supervisor.state.get("task_checkpoint")
                        if agent.session
                        else None
                    ),
                    "interruption_type": (
                        agent.interruption_type.value
                        if agent.interruption_type
                        else InterruptionType.USER_CANCELLED.value
                    ),
                    "interruption_reason": (
                        agent.interruption_reason
                        or "User cancelled the turn (Ctrl+C or Escape)."
                    ),
                    "summary": self._turn_summary(completed=False, interrupted=True),
                },
            )
        except Exception as exc:
            self._agent_state = "idle"
            self._active_call_id = None
            self._active_tool_name = None
            await self.emit(
                "agent_error",
                {"error": f"{type(exc).__name__}: {exc}", "details": {}},
            )
        finally:
            self._pending_display_message = None
            if not interrupted:
                self._agent_state = "idle"
            self._active_call_id = None
            self._active_tool_name = None

    async def _ensure_browser_engine(self, cdp_ws_url: str | None = None):
        """Return the shared Patchright engine, recreating it when the target changes.

        When ``cdp_ws_url`` is present, Patchright attaches to the desktop
        shell's visible Edge instance instead of launching its own browser.
        If a standalone engine (or one attached to a previous Edge instance)
        exists, it is disconnected first so the UI and the agent always share
        one browser.
        """
        if cdp_ws_url:
            self._cdp_ws_url = cdp_ws_url
        desired = getattr(self, "_cdp_ws_url", None)
        lock = getattr(self, "_browser_engine_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._browser_engine_lock = lock
        async with lock:
            engine = getattr(self, "_browser_engine", None)
            if engine is not None:
                current = getattr(getattr(engine, "config", None), "cdp_ws_url", None)
                engine_cwd = getattr(self, "_browser_engine_cwd", None)
                if current == desired and (engine_cwd is None or engine_cwd == self.config.cwd):
                    return engine
                try:
                    shutdown = getattr(engine, "shutdown", None)
                    if shutdown is not None:
                        await shutdown()
                except Exception:
                    logger.debug("Failed to shut down stale browser engine", exc_info=True)
                self._browser_engine = None
                self._browser_engine_cwd = None

            from tools.browser.patchright_engine import BrowserConfig, PatchrightBrowserEngine

            upload_root = self.config.cwd / ".kryth-browser-uploads"
            upload_root.mkdir(parents=True, exist_ok=True)
            download_dir = self.config.cwd / ".kryth-browser-downloads"
            download_dir.mkdir(parents=True, exist_ok=True)
            config = BrowserConfig(
                headless=not bool(desired),
                # Workspace files are uploadable; the browser cannot read
                # paths outside the workspace.
                allowed_upload_roots=[upload_root, self.config.cwd],
                downloads_dir=download_dir,
                cdp_ws_url=desired,
                user_data_dir=None if desired else (self.config.cwd / ".kryth" / "browser-profile"),
                state_file=None if desired else (self.config.cwd / ".kryth" / "browser-tabs.json"),
            )
            engine = PatchrightBrowserEngine(config)
            self._browser_engine = engine
            self._browser_engine_cwd = self.config.cwd
            return engine

    async def _acquire_desktop_browser_endpoint(self) -> str | None:
        """Ask the desktop frontend to ensure its shared browser session.

        Returns the CDP WebSocket URL when the host is ready, an empty string
        when the host explicitly reports no browser, or ``None`` when no host
        answered (in which case the internal headless browser is used).
        """
        if not self._desktop_browser_host:
            return None
        request_id = uuid.uuid4().hex
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending_browser_sessions[request_id] = future
        try:
            await self.emit("browser_session_request", {"request_id": request_id})
            try:
                endpoint = await asyncio.wait_for(future, timeout=12.0)
            except asyncio.TimeoutError:
                logger.warning(
                    "Desktop browser session request timed out; falling back to internal browser"
                )
                return None
            if isinstance(endpoint, str) and endpoint.strip():
                return endpoint.strip()
            return ""
        finally:
            self._pending_browser_sessions.pop(request_id, None)

    async def _handle_browser_session_response(
        self, payload: Any, rid: str | None = None
    ) -> None:
        endpoint: str | None = None
        if isinstance(payload, dict):
            request_id = payload.get("request_id")
            value = payload.get("cdp_ws_url")
            if isinstance(value, str):
                endpoint = value.strip()
            future = self._pending_browser_sessions.get(str(request_id)) if request_id else None
            if future is not None and not future.done():
                future.set_result(endpoint or "")
        await self.emit(
            "command_result",
            {
                "command": "browser_session_response",
                "ok": True,
                "data": {"cdp_ws_url": endpoint or ""},
            },
            request_id=rid,
        )

    async def ensure_browser_ready(self, cdp_ws_url: str | None = None):
        """Ensure a live browser session is ready before any browser action.

        The side panel does not need to be open: when the desktop host is
        available it creates/attaches the single shared browser lazily and
        returns its CDP endpoint; otherwise the internal headless browser is
        started on demand. Safe to call before every action.
        """
        async with self._browser_ready_lock:
            if cdp_ws_url:
                self._cdp_ws_url = cdp_ws_url
            elif self._desktop_browser_host:
                endpoint = await self._acquire_desktop_browser_endpoint()
                if endpoint is not None:
                    self._cdp_ws_url = endpoint or None
            engine = await self._ensure_browser_engine(self._cdp_ws_url)
            start = getattr(engine, "start", None)
            if callable(start):
                await start()
            return engine

    async def _dispatch_browser_action(
        self, action: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute a browser action through the managed Patchright engine.

        When the browser target is ``internal`` (the desktop default), the
        action runs directly in Patchright Chromium owned by this service --
        no round-trip through the Tauri frontend is needed. When the target is
        ``external``, the action is forwarded to the paired extension via MCP.

        If ``params`` contains ``cdp_ws_url``, Patchright connects to that
        existing CDP endpoint instead of launching a new browser. This enables
        the frontend UI and AI agent to share the same Chromium process.
        """
        params = params or {}
        if self._browser_target == "external" and self._browser_manager is not None:
            mcp_client = getattr(self._browser_manager, "_mcp_client", None)
            if mcp_client is not None and hasattr(mcp_client, "call_tool"):
                raw = await mcp_client.call_tool("browser__bsk_page", {"action": action, **params})
                return {"ok": True, "raw": raw}

        # Extract CDP WebSocket URL if provided (for shared-browser mode).
        cdp_ws_url = params.get("cdp_ws_url")
        if cdp_ws_url:
            self._cdp_ws_url = cdp_ws_url

        # When the desktop host is available, route the action through the
        # native WebView2 (Tauri) instead of Patchright. The frontend receives
        # ``browser_action_request``, calls the appropriate Tauri command, and
        # replies with ``browser_action_response``.
        if getattr(self, "_desktop_browser_host", False):
            # Resolve the active session through the authoritative registry when
            # available. If the registry is empty (for example, before the user
            # opens the browser panel or before the first tabs-updated sync),
            # still forward the request to the desktop frontend so it can call
            # `browserEnsureReady()` and lazily create/attach the WebView2 pane.
            caller_specified_tab = bool(params and params.get("tab_id"))
            active_session = await self.get_active_session()

            for attempt in range(2):
                request_id = uuid.uuid4().hex
                future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
                self._pending_browser_actions[request_id] = future
                try:
                    dispatch_params = dict(params) if params else {}
                    used_target_id: str | None = None
                    if attempt == 0 and active_session and not caller_specified_tab:
                        target_id, session_id, generation = active_session
                        used_target_id = target_id
                        # Include the resolved target_id, session_id, and generation token
                        # so the Rust side can validate against its own registry.
                        dispatch_params["tab_id"] = target_id  # tab_id IS the CDP target_id
                        dispatch_params["_generation"] = generation
                        dispatch_params["_session_id"] = session_id

                    await self.emit(
                        "browser_action_request",
                        {"request_id": request_id, "action": action, "params": dispatch_params},
                    )
                    try:
                        result = await asyncio.wait_for(future, timeout=30.0)
                    except asyncio.TimeoutError:
                        logger.warning(
                            "Desktop browser action timed out; action=%s request_id=%s",
                            action,
                            request_id,
                        )
                        return {
                            "ok": False,
                            "action": str(action or ""),
                            "request_id": request_id,
                            "error": "Browser action timed out",
                            "message": "Browser action timed out",
                        }
                    if not isinstance(result, dict):
                        return {"ok": False, "error": "Invalid browser action response"}
                    err_text = str(result.get("error") or result.get("message") or "")
                    if (
                        attempt == 0
                        and not caller_specified_tab
                        and used_target_id
                        and not result.get("ok", False)
                        and ("BROWSER_TAB_NOT_FOUND" in err_text or "BROWSER_GENERATION_MISMATCH" in err_text)
                    ):
                        await self.remove_tab(used_target_id)
                        active_session = None
                        continue
                    return result
                finally:
                    self._pending_browser_actions.pop(request_id, None)

        # Internal target: run through the managed Patchright engine owned by
        # this service when no native desktop browser host is attached.
        engine = getattr(self, "_browser_engine", None)
        if engine is not None:
            try:
                raw = await engine.execute(action, params)
                if isinstance(raw, dict):
                    return raw
                return {"ok": True, "action": str(action or ""), "result": raw}
            except Exception as exc:
                return {
                    "ok": False,
                    "action": str(action or ""),
                    "error": f"{type(exc).__name__}: {exc}",
                    "message": str(exc),
                }
        return {
            "ok": False,
            "action": str(action or ""),
            "error": "browser-unavailable",
            "message": "Native browser (WebView2) is unavailable in this session.",
        }

    async def _handle_browser_action_response(
        self, payload: Any, rid: str | None = None
    ) -> None:
        request_id = None
        result: Any = None
        if isinstance(payload, dict):
            request_id = payload.get("request_id")
            result = payload.get("result", payload)
        future = self._pending_browser_actions.get(str(request_id)) if request_id else None
        if future is not None and not future.done():
            try:
                future.set_result(result)
            except Exception:
                pass

    async def _handle_browser_tabs_updated(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        """Update tracked browser tabs and active tab from frontend."""
        if not isinstance(payload, dict):
            return
        tabs = payload.get("tabs")
        if isinstance(tabs, list):
            self._browser_tabs = tabs
        active_tab_id = payload.get("active_tab_id")
        if isinstance(active_tab_id, str) and active_tab_id:
            self._current_browser_tab_id = active_tab_id
            # Read the generation from the event payload (sent by Rust)
            active_generation = payload.get("active_generation")
            if isinstance(active_generation, int) and active_generation > 0:
                # Sync the registry with the generation from Rust
                async with self._active_tab_lock:
                    self._active_tab_generation = active_generation
                    # Find the tab in our tracked tabs to get target_id
                    target_id = None
                    for tab in self._browser_tabs:
                        if tab.get("tab_id") == active_tab_id or tab.get("id") == active_tab_id:
                            target_id = tab.get("tab_id") or tab.get("id")
                            break
                    if target_id:
                        # Update or create registry entry with the authoritative generation
                        existing = self._active_tab_registry.get(active_tab_id)
                        if existing:
                            _, session_id, _ = existing
                            self._active_tab_registry[active_tab_id] = (target_id, session_id, active_generation)
                        else:
                            self._active_tab_registry[active_tab_id] = (target_id, "", active_generation)
                        logger.debug(
                            "Active tab registry synced from event: tab_id=%s target_id=%s generation=%d",
                            active_tab_id,
                            target_id,
                            active_generation,
                        )
            else:
                # Fallback: synchronize without generation (legacy)
                await self._sync_active_tab_registry(active_tab_id)

    # =========================================================================
    # Authoritative Active-Tab Registry
    # =========================================================================
    #
    # This registry is the single source of truth for mapping the active tab
    # to its CDP target_id and session_id. All browser commands MUST resolve
    # their target through get_active_session().
    #
    # The registry uses a generation token to prevent stale sessions from being
    # used during concurrent tab switches.
    # =========================================================================

    async def _sync_active_tab_registry(self, active_tab_id: str) -> None:
        """Synchronize the authoritative registry with the active tab from frontend.

        This is called when the frontend emits a browser:tabs-updated event with
        a new active_tab_id. It updates the registry atomically with a new generation.
        """
        async with self._active_tab_lock:
            # Find the tab in our tracked tabs to get target_id
            target_id = None
            for tab in self._browser_tabs:
                if tab.get("tab_id") == active_tab_id or tab.get("id") == active_tab_id:
                    target_id = tab.get("tab_id") or tab.get("id")
                    break

            if target_id:
                # We have the target_id, but need the session_id from Rust.
                # The session_id will be populated when Rust sends the session
                # attachment event, or we can request it. For now, store what we have.
                # The session_id will be resolved via get_active_session() which
                # queries the Rust side if needed.
                self._active_tab_generation += 1
                gen = self._active_tab_generation
                # Store with placeholder session_id; will be resolved on first use
                self._active_tab_registry[active_tab_id] = (target_id, "", gen)
                logger.debug(
                    "Active tab registry synced: tab_id=%s target_id=%s generation=%d",
                    active_tab_id,
                    target_id,
                    gen,
                )

    async def register_tab(self, tab_id: str, target_id: str, session_id: str = "") -> None:
        """Register a new tab in the authoritative registry."""
        async with self._active_tab_lock:
            self._active_tab_generation += 1
            gen = self._active_tab_generation
            self._active_tab_registry[tab_id] = (target_id, session_id, gen)
            logger.debug(
                "Tab registered: tab_id=%s target_id=%s session_id=%s generation=%d",
                tab_id,
                target_id,
                session_id or "(pending)",
                gen,
            )

    async def attach_session(self, tab_id: str, session_id: str) -> None:
        """Attach a CDP session to a registered tab."""
        async with self._active_tab_lock:
            if tab_id in self._active_tab_registry:
                target_id, _, gen = self._active_tab_registry[tab_id]
                self._active_tab_registry[tab_id] = (target_id, session_id, gen)
                logger.debug(
                    "Session attached: tab_id=%s session_id=%s generation=%d",
                    tab_id,
                    session_id,
                    gen,
                )

    async def set_active_tab(self, tab_id: str) -> int:
        """Set the active tab and return the new generation token.

        Returns the generation token that callers must validate before
        dispatching commands to ensure the tab hasn't changed.
        """
        async with self._active_tab_lock:
            if tab_id not in self._active_tab_registry:
                # Tab not registered yet; it will be synced from frontend
                logger.warning("set_active_tab called for unregistered tab: %s", tab_id)
            self._current_browser_tab_id = tab_id
            self._active_tab_generation += 1
            gen = self._active_tab_generation
            logger.debug("Active tab set: tab_id=%s generation=%d", tab_id, gen)
            return gen

    async def get_active_session(self) -> tuple[str, str, int] | None:
        """Get the active session (target_id, session_id, generation).

        This is the SINGLE CENTRAL FUNCTION that all browser commands MUST use
        to resolve their CDP target. Never accept a stale session from a previous
        tab as an implicit fallback.

        Returns (target_id, session_id, generation) or None if no active tab.
        """
        async with self._active_tab_lock:
            active_tab_id = self._current_browser_tab_id
            if not active_tab_id:
                return None
            entry = self._active_tab_registry.get(active_tab_id)
            if not entry:
                return None
            target_id, session_id, gen = entry
            return (target_id, session_id, gen)

    async def remove_tab(self, tab_id: str) -> None:
        """Remove a tab from the registry."""
        async with self._active_tab_lock:
            if tab_id in self._active_tab_registry:
                del self._active_tab_registry[tab_id]
                logger.debug("Tab removed: tab_id=%s", tab_id)
            if self._current_browser_tab_id == tab_id:
                self._current_browser_tab_id = None
                # Fallback to first available tab
                if self._active_tab_registry:
                    first_tab = next(iter(self._active_tab_registry))
                    self._current_browser_tab_id = first_tab

    async def recover_session(self, tab_id: str, session_id: str) -> bool:
        """Recover or reattach a disconnected session for a tab.

        Returns True if recovery succeeded.
        """
        async with self._active_tab_lock:
            if tab_id in self._active_tab_registry:
                target_id, _, gen = self._active_tab_registry[tab_id]
                self._active_tab_registry[tab_id] = (target_id, session_id, gen)
                logger.debug("Session recovered: tab_id=%s session_id=%s", tab_id, session_id)
                return True
            return False

    async def handle_target_destruction(self, target_id: str) -> None:
        """Handle CDP target destruction - remove any tabs pointing to this target."""
        async with self._active_tab_lock:
            tabs_to_remove = [
                tab_id
                for tab_id, (tid, _, _) in self._active_tab_registry.items()
                if tid == target_id
            ]
            for tab_id in tabs_to_remove:
                del self._active_tab_registry[tab_id]
                logger.debug("Tab removed due to target destruction: tab_id=%s target_id=%s", tab_id, target_id)
            if self._current_browser_tab_id in tabs_to_remove:
                self._current_browser_tab_id = None
                if self._active_tab_registry:
                    self._current_browser_tab_id = next(iter(self._active_tab_registry))

    async def handle_navigation_popup(self, opener_tab_id: str, new_target_id: str, new_session_id: str) -> str:
        """Handle a new tab/popup created by navigation (target=_blank, window.open).

        Creates a new tab entry, associates it with the new target, and registers it
        without corrupting the existing registry. Preserves the current active tab
        unless the product behavior explicitly activates the new tab.

        Returns the new tab_id.
        """
        async with self._active_tab_lock:
            self._active_tab_generation += 1
            gen = self._active_tab_generation
            new_tab_id = f"{opener_tab_id}-popup-{gen}"
            self._active_tab_registry[new_tab_id] = (new_target_id, new_session_id, gen)
            logger.debug(
                "Popup tab registered: tab_id=%s target_id=%s opener=%s generation=%d",
                new_tab_id,
                new_target_id,
                opener_tab_id,
                gen,
            )
            return new_tab_id

    def _get_current_browser_tab_id(self) -> str | None:
        """Get the currently active browser tab ID."""
        return self._current_browser_tab_id

    def _reset_plan_before_turn(self, agent: Agent) -> None:
        plan_tool = agent.session.tool_registry.get("plan") if agent.session else None
        if plan_tool is not None and hasattr(plan_tool, "reset"):
            plan_tool.reset()
        self._sync_plan_from_agent()

    def _turn_summary(self, *, completed: bool, interrupted: bool) -> dict[str, Any]:
        return {
            "completed": completed,
            "interrupted": interrupted,
            "files_inspected": len(self._files_inspected),
            "files_modified": len(self._files_modified) + self._patch_files_modified,
            "tests_passed": list(self._tests_passed) if self._tests_passed else None,
        }

    async def _forward_agent_event(self, event: AgentEvent) -> None:
        et = event.type
        data = dict(event.data)

        if et == AgentEventType.AGENT_START:
            self._cycle_counter = 0
            self._cycle_id = None
            self._cycle_phase = None
            self._cycle_files = {}
            self._turn_text_buffer = ""
            self._last_completed_text = ""
            self._assistant_final_emitted = False
            self._agent_state = "thinking"
            turns = self._agent.session.turns if self._agent and self._agent.session else 0
            display = getattr(self, "_pending_display_message", None)
            if isinstance(display, str) and display.strip():
                data = dict(data)
                data["message"] = display
            await self.emit("agent_start", {**data, "turn": turns})

        elif et == AgentEventType.USAGE:
            usage = data.get("usage") or {}
            turn_usage = data.get("turn_usage") or usage
            self._turn_tokens = int(turn_usage.get("total_tokens", 0) or 0)
            if self._turn_tokens:
                self._last_turn_tokens = self._turn_tokens

            prompt_tokens = usage.get("prompt_tokens", 0) or 0
            context_window = self.config.effective_context_window
            if not isinstance(prompt_tokens, (int, float)) or prompt_tokens < 0:
                self._context_tokens = 0
                self._context_state = "unavailable"
            elif context_window and prompt_tokens > context_window:
                self._context_tokens = int(prompt_tokens)
                self._context_state = "overflow"
            else:
                self._context_tokens = int(prompt_tokens)
                self._context_state = "ok"

            utilization = (
                min(self._context_tokens / context_window, 1.0)
                if context_window and self._context_tokens
                else 0.0
            )
            await self.emit(
                "usage",
                {
                    "usage": usage,
                    "turn_usage": turn_usage,
                    "context_tokens": self._context_tokens,
                    "context_window": context_window,
                    "context_utilization": utilization,
                    "context_state": self._context_state,
                },
            )

        elif et == AgentEventType.CONTEXT_BUDGET:
            await self.emit("context_budget", data)

        elif et == AgentEventType.COMPACTION_DONE:
            await self.emit("compaction_done", data)

        elif et == AgentEventType.REASONING_DELTA:
            await self.emit("reasoning_delta", data)

        elif et == AgentEventType.REASONING_COMPLETE:
            await self.emit("reasoning_complete", data)

        elif et == AgentEventType.CYCLE_ACTIVITY:
            await self.emit("cycle_activity", data)

        elif et == AgentEventType.MILESTONE_TEXT:
            from agent.agent import is_trivial_tool_preamble

            milestone = str(data.get("content") or "").strip()
            if milestone and not is_trivial_tool_preamble(milestone):
                payload = dict(data)
                payload["content"] = milestone
                if self._cycle_id:
                    payload.setdefault("cycle_id", self._cycle_id)
                await self.emit("milestone_text", payload)

        elif et == AgentEventType.FILE_CHANGES_SUMMARY:
            await self.emit("file_changes_summary", data)

        elif et == AgentEventType.TEXT_DELTA:
            self._agent_state = "responding"
            chunk = str(data.get("content") or "")
            if chunk:
                self._turn_text_buffer += chunk
            await self.emit("text_delta", data)

        elif et == AgentEventType.TEXT_COMPLETE:
            content = str(data.get("content") or "")
            if content:
                self._last_completed_text = content
            await self.emit("text_complete", data)
            if content and not self._assistant_final_emitted:
                await self._emit_assistant_final(content)

        elif et == AgentEventType.TOOL_CALL_START:
            call_id = str(data.get("call_id", ""))
            name = str(data.get("name", "unknown"))
            args = data.get("arguments") or {}
            self._active_call_id = call_id
            self._active_tool_name = name
            self._call_arguments[call_id] = dict(args)
            self._agent_state = "running"
            verify_names = {"bash", "terminal_start", "terminal_exec", "terminal_run", "pytest", "test"}
            phase = "verify" if name in verify_names else "work"
            if self._cycle_id is None:
                self._cycle_counter = 1
                self._cycle_id = f"cycle-{self._cycle_counter}"
                self._cycle_phase = phase
            elif phase != self._cycle_phase:
                self._cycle_counter += 1
                self._cycle_id = f"cycle-{self._cycle_counter}"
                self._cycle_phase = phase
            await self.emit(
                "cycle_activity",
                {
                    "phase": "start",
                    "cycle_id": self._cycle_id,
                    "tool_phase": phase,
                    "call_id": call_id,
                    "name": name,
                    "tool_kind": self._tool_kind(name),
                    "arguments": self._relativise(args),
                },
            )
            await self.emit(
                "tool_call_start",
                {
                    "call_id": call_id,
                    "name": name,
                    "tool_kind": self._tool_kind(name),
                    "arguments": self._relativise(args),
                    "raw_arguments": args,
                },
            )

        elif et == AgentEventType.TOOL_CALL_COMPLETE:
            call_id = str(data.get("call_id", ""))
            name = str(data.get("name", "unknown"))
            success = bool(data.get("success", False))
            output = str(data.get("output") or "")
            metadata = data.get("metadata") or {}
            if name == "ask_user" and metadata.get("is_secret"):
                # Secret answers go to the model, but must never appear in
                # bridge events, logs, or renderer state.
                output = "User provided secret input: (redacted)"
                safe_metadata = dict(metadata)
                safe_metadata.pop("answer", None)
                safe_metadata["redacted"] = True
                data["output"] = output
                data["metadata"] = safe_metadata
                metadata = safe_metadata
            if name == "ask_user":
                timed_out_request_id = self._user_input_call_map.pop(call_id, None)
                if timed_out_request_id:
                    await self.emit(
                        "user_input_resolved",
                        {
                            "session_id": (
                                self._agent.session.session_id
                                if self._agent is not None and self._agent.session is not None
                                else ""
                            ),
                            "request_id": timed_out_request_id,
                            "answered": False,
                            "skipped": bool(metadata.get("skipped", False)),
                            "cancelled": True,
                            "source": "ask_user",
                            "input_type": str(metadata.get("input_type") or "text"),
                            "reason": "Question closed without a submitted answer.",
                        },
                    )
            truncated = bool(data.get("truncated", False))
            raw_args = self._call_arguments.pop(call_id, {})

            if self._active_call_id == call_id:
                self._active_call_id = None
                self._active_tool_name = None
            await self._flush_progress()
            self._agent_state = "thinking"

            if name == "plan":
                self._plan_snapshot = dict(metadata)
                await self.emit("plan_updated", self._plan_snapshot)

            attachments: list[dict[str, Any]] = []
            if name in {"write", "edit", "apply_patch"}:
                file_diffs = metadata.get("file_diffs")
                if isinstance(file_diffs, list):
                    for item in file_diffs:
                        if isinstance(item, dict) and item.get("diff"):
                            raw_path = str(item.get("path") or "")
                            rel_path = (
                                str(display_path_relative_to_cwd(raw_path, self.config.cwd))
                                if raw_path
                                else ""
                            )
                            attachments.append(
                                FileDiffAttachment.from_diff(
                                    rel_path,
                                    str(item["diff"]),
                                    is_new_file=bool(item.get("is_new_file", False)),
                                ).to_dict()
                            )
                elif isinstance(data.get("diff") or metadata.get("diff"), str) and (
                    data.get("diff") or metadata.get("diff")
                ):
                    diff_str = str(data.get("diff") or metadata.get("diff"))
                    raw_path = str(metadata.get("path") or raw_args.get("path") or "")
                    rel_path = (
                        str(display_path_relative_to_cwd(raw_path, self.config.cwd))
                        if raw_path
                        else ""
                    )
                    attachments.append(
                        FileDiffAttachment.from_diff(
                            rel_path,
                            diff_str,
                            is_new_file=bool(metadata.get("is_new_file", name == "write")),
                        ).to_dict()
                    )
            elif name in {"bash", "terminal_start", "terminal_write", "terminal_output"}:
                command = str(
                    metadata.get("command")
                    or raw_args.get("command")
                    or ""
                )
                raw_exit = (
                    data.get("exit_code")
                    if data.get("exit_code") is not None
                    else metadata.get("exit_code")
                )
                exit_code = int(raw_exit) if isinstance(raw_exit, int) else None
                raw_cwd = metadata.get("cwd") or raw_args.get("cwd")
                cwd_str = str(raw_cwd) if raw_cwd else None
                attachments.append(
                    TerminalOutputAttachment(
                        call_id=call_id,
                        command=command,
                        output=output,
                        exit_code=exit_code,
                        cwd=cwd_str,
                        truncated=truncated,
                    ).to_dict()
                )

            if success and name in {"write", "edit", "apply_patch", "multi_write"}:
                await self._accumulate_file_changes(name, data, metadata, raw_args)

            if success:
                target = metadata.get("path")
                if isinstance(target, str) and target:
                    rel_target = str(display_path_relative_to_cwd(target, self.config.cwd))
                    if name == "read":
                        self._files_inspected.add(rel_target)
                    elif name in {"write", "edit"}:
                        self._files_modified.add(rel_target)
                patch_files = metadata.get("files") if name == "apply_patch" else None
                if isinstance(patch_files, int) and patch_files > 0:
                    self._patch_files_modified += patch_files
                if name == "bash":
                    match = re.search(
                        r"(?P<passed>\d+)\s+passed(?:,\s*(?P<failed>\d+)\s+failed)?",
                        output,
                        re.IGNORECASE,
                    )
                    if match and not truncated:
                        passed = int(match.group("passed"))
                        failed_count = int(match.group("failed") or 0)
                        self._tests_passed = (passed, passed + failed_count)

            await self.emit(
                "tool_call_complete",
                {
                    **data,
                    "tool_kind": self._tool_kind(name),
                    "attachments": attachments,
                },
            )

        elif et == AgentEventType.AGENT_END:
            self._agent_state = "idle"
            response = data.get("response")
            if not response:
                response = self._last_completed_text or self._turn_text_buffer or None
                if response:
                    data["response"] = response
            if response and not self._assistant_final_emitted:
                await self._emit_assistant_final(str(response))
            self._last_completed_text = ""
            self._turn_text_buffer = ""
            self._assistant_final_emitted = False
            execution_status = data.get("execution_status")
            task_checkpoint = data.get("task_checkpoint") or {}
            completed = (
                execution_status == "TASK_COMPLETED"
                or task_checkpoint.get("status") == "completed"
            )
            interrupted = bool(data.get("interruption_type"))
            await self.emit(
                "agent_end",
                {
                    **data,
                    "summary": self._turn_summary(
                        completed=completed, interrupted=interrupted
                    ),
                },
            )

        elif et == AgentEventType.AGENT_ERROR:
            self._agent_state = "idle"
            payload = dict(data)
            if not payload.get("error_id"):
                payload["error_id"] = uuid.uuid4().hex[:12]
            await self.emit("agent_error", payload)

    async def _emit_assistant_final(self, content: str) -> None:
        session = self._agent.session if self._agent is not None else None
        self._assistant_final_emitted = True
        payload: dict[str, Any] = {"content": content}
        if session is not None:
            payload["session_id"] = getattr(session, "session_id", "")
            payload["title"] = getattr(session, "title", "")
        await self.emit("assistant_final", payload)

    @staticmethod
    def _count_diff_lines(diff_text: str) -> tuple[int, int]:
        if not diff_text:
            return 0, 0
        additions = 0
        deletions = 0
        for line in diff_text.splitlines():
            if line.startswith("+++") or line.startswith("---"):
                continue
            if line.startswith("+"):
                additions += 1
            elif line.startswith("-"):
                deletions += 1
        return additions, deletions

    async def _accumulate_file_changes(
        self,
        name: str,
        data: dict[str, Any],
        metadata: dict[str, Any],
        raw_args: dict[str, Any],
    ) -> None:
        entries: list[dict[str, Any]] = []
        file_diffs = metadata.get("file_diffs")
        if isinstance(file_diffs, list) and file_diffs:
            for item in file_diffs:
                if not isinstance(item, dict):
                    continue
                entries.append(
                    {
                        "path": str(item.get("path") or ""),
                        "diff": str(item.get("diff") or ""),
                        "is_new_file": bool(item.get("is_new_file", False)),
                        "original_content": str(item.get("original_content") or ""),
                        "modified_content": str(item.get("modified_content") or ""),
                    }
                )
        else:
            path = str(metadata.get("path") or raw_args.get("path") or "")
            original = str(data.get("original_content") or "")
            entries.append(
                {
                    "path": path,
                    "diff": str(data.get("diff") or metadata.get("diff") or ""),
                    "is_new_file": bool(
                        metadata.get("is_new_file", False)
                        or (name == "write" and not original)
                    ),
                    "original_content": original,
                    "modified_content": str(data.get("modified_content") or ""),
                }
            )
        changed = False
        for item in entries:
            raw_path = item["path"].strip()
            if not raw_path:
                continue
            rel_path = str(display_path_relative_to_cwd(raw_path, self.config.cwd))
            diff_text = item["diff"]
            additions, deletions = self._count_diff_lines(diff_text)
            if not diff_text and (item["original_content"] or item["modified_content"]):
                import difflib

                computed = "\n".join(
                    difflib.unified_diff(
                        item["original_content"].splitlines(),
                        item["modified_content"].splitlines(),
                        lineterm="",
                    )
                )
                additions, deletions = self._count_diff_lines(computed)
            current = self._cycle_files.get(rel_path)
            if current is None:
                current = {
                    "path": rel_path,
                    "additions": 0,
                    "deletions": 0,
                    "is_new_file": False,
                    "diff": "",
                    "original_content": "",
                    "modified_content": "",
                }
                self._cycle_files[rel_path] = current
            current["additions"] += additions
            current["deletions"] += deletions
            current["is_new_file"] = current["is_new_file"] or bool(item["is_new_file"])
            if not current["original_content"] and item["original_content"]:
                current["original_content"] = item["original_content"]
            if item["modified_content"]:
                current["modified_content"] = item["modified_content"]
            if diff_text:
                current["diff"] = diff_text
            changed = True
        if changed:
            files = list(self._cycle_files.values())
            await self.emit(
                "file_changes_summary",
                {
                    "files": files,
                    "totalFiles": len(files),
                    "additions": sum(int(f.get("additions", 0)) for f in files),
                    "deletions": sum(int(f.get("deletions", 0)) for f in files),
                },
            )

    def _revoke_task_authorizations(self) -> None:
        if self._agent is None or self._agent.session is None:
            return
        session = self._agent.session
        try:
            if hasattr(session, "cancel_all_tasks"):
                session.cancel_all_tasks()
            manager = getattr(session, "approval_manager", None)
            if manager is not None:
                manager.cancel_all_tasks()
        except Exception:
            logger.debug("Failed to revoke task authorizations", exc_info=True)

    async def _handle_interrupt(self, rid: str | None) -> None:
        self._revoke_task_authorizations()
        cancelled = False
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
            cancelled = True
        await self._cancel_pending_user_inputs("Interrupted by user.")
        await self._cancel_pending_mcp_auths("Interrupted by user.")
        await self.emit(
            "command_result",
            {"command": "interrupt", "ok": True, "data": {"cancelled": cancelled}},
            request_id=rid,
        )

    async def _emit_user_input_required(self, payload: dict[str, Any]) -> None:
        """Publish a pending ask_user / MCP elicitation question to the UI."""
        session = self._agent.session if self._agent is not None else None
        data: dict[str, Any] = {
            "session_id": str(
                payload.get("session_id") or (session.session_id if session else "")
            ),
            "request_id": str(payload.get("request_id") or ""),
            "question": str(payload.get("question") or ""),
            "options": [str(option) for option in (payload.get("options") or [])],
            "multi_select": bool(payload.get("multi_select", False)),
            "input_type": str(payload.get("input_type") or "text"),
            "allow_custom": bool(payload.get("allow_custom", True)),
            "source": str(payload.get("source") or "ask_user"),
        }
        for optional_key in ("call_id", "url", "elicitation_id"):
            value = payload.get(optional_key)
            if value:
                data[optional_key] = value
        call_id = str(payload.get("call_id") or "")
        if call_id and data["request_id"]:
            self._user_input_call_map[call_id] = data["request_id"]
        self._agent_state = "awaiting_user_input"
        await self.emit("user_input_required", data)

    async def _handle_submit_user_input(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        session = self._agent.session if self._agent is not None else None
        request_id = str(payload.get("request_id") or "").strip()
        session_id = str(payload.get("session_id") or "").strip()
        pending = session.pending_user_inputs if session is not None else {}
        future = pending.get(request_id) if request_id else None
        error: str | None = None
        if session is None:
            error = "Agent session is not initialized."
        elif not request_id:
            error = "request_id is required."
        elif future is None or future.done():
            error = f"No pending user input matches '{request_id}'."
        elif session_id and session_id != session.session_id:
            error = f"User input request belongs to a different session."
        if error is not None:
            await self.emit(
                "command_result",
                {"command": "submit_user_input", "ok": False, "message": error},
                request_id=rid,
            )
            return

        skipped = bool(payload.get("skipped"))
        answer = None if skipped else payload.get("answer")
        if not skipped and answer is None:
            answer = ""
        info = dict(session.pending_user_input_payloads.get(request_id) or {})
        call_id = str(info.get("call_id") or "")
        if call_id:
            self._user_input_call_map.pop(call_id, None)
        resolved = session.resolve_user_input(request_id, answer, skipped=skipped)
        if not resolved:
            await self.emit(
                "command_result",
                {
                    "command": "submit_user_input",
                    "ok": False,
                    "message": f"No pending user input matches '{request_id}'.",
                },
                request_id=rid,
            )
            return

        # Never echo the answer back over the bridge. Secrets are especially
        # sensitive, and the UI already records its own local summary.
        resolved_data = {
            "session_id": session.session_id,
            "request_id": request_id,
            "answered": not skipped,
            "skipped": skipped,
            "cancelled": False,
            "source": str(info.get("source") or "ask_user"),
            "input_type": str(info.get("input_type") or "text"),
        }
        await self.emit("user_input_resolved", resolved_data)
        if self._agent_state == "awaiting_user_input":
            self._agent_state = "thinking"
        await self.emit(
            "command_result",
            {"command": "submit_user_input", "ok": True, "data": resolved_data},
            request_id=rid,
        )

    async def _cancel_pending_user_inputs(
        self, reason: str = "Session interrupted."
    ) -> int:
        session = self._agent.session if self._agent is not None else None
        if session is None:
            return 0
        pending = list(getattr(session, "pending_user_inputs", {}).items())
        payloads = {
            request_id: dict(
                getattr(session, "pending_user_input_payloads", {}).get(request_id) or {}
            )
            for request_id, _future in pending
        }
        cancel = getattr(session, "cancel_pending_user_inputs", None)
        cancelled = cancel(reason) if callable(cancel) else 0
        if not callable(cancel):
            for _request_id, future in pending:
                if not future.done():
                    future.cancel(reason)
                    cancelled += 1
        for request_id, _future in pending:
            info = payloads.get(request_id, {})
            call_id = str(info.get("call_id") or "")
            if call_id:
                self._user_input_call_map.pop(call_id, None)
            await self.emit(
                "user_input_resolved",
                {
                    "session_id": info.get("session_id") or session.session_id,
                    "request_id": request_id,
                    "answered": False,
                    "skipped": True,
                    "cancelled": True,
                    "source": str(info.get("source") or "ask_user"),
                    "input_type": str(info.get("input_type") or "text"),
                    "reason": reason,
                },
            )
        if self._agent_state == "awaiting_user_input":
            self._agent_state = "idle"
        return cancelled

    async def _cancel_pending_mcp_auths(
        self, reason: str = "Session interrupted."
    ) -> int:
        session = self._agent.session if self._agent is not None else None
        if session is None:
            return 0
        payloads = {
            name: dict(info or {})
            for name, info in (getattr(session, "pending_mcp_auth_payloads", {}) or {}).items()
        }
        cancel = getattr(session, "cancel_pending_mcp_auths", None)
        cancelled = cancel(reason) if callable(cancel) else 0
        for name, info in payloads.items():
            await self.emit(
                "mcp_auth_error",
                {
                    "server_name": info.get("server_name") or name,
                    "cancelled": True,
                    "message": reason,
                },
            )
        return cancelled

    def _sync_approval_manager(self) -> None:
        if self._agent and self._agent.session:
            manager = getattr(self._agent.session, "approval_manager", None)
            if manager is not None:
                manager.approval_policy = self.config.approval

    async def _emit_policy_changed(self) -> None:
        policy = self.config.approval
        await self.emit(
            "approval_policy_changed",
            {
                "approval_policy": policy.value,
                "label": policy.label,
                "summary": policy.summary,
                "risk": policy.risk,
            },
        )

    async def _handle_set_mode(self, payload: dict[str, Any], rid: str | None) -> None:
        raw = ""
        if payload.get("cycle"):
            modes = list(ExecutionMode)
            idx = modes.index(self.config.execution_mode)
            new_mode = modes[(idx + 1) % len(modes)]
        else:
            raw = str(payload.get("mode") or "").lower().strip()
            if raw not in MODE_MAP:
                await self.emit(
                    "command_result",
                    {
                        "command": "set_mode",
                        "ok": False,
                        "message": f"Unknown mode: {raw}. Available: auto, manual, plan, accept-edits",
                    },
                    request_id=rid,
                )
                return
            new_mode = MODE_MAP[raw]

        self.config.execution_mode = new_mode
        if self._agent and self._agent.session:
            self._agent.session.execution_mode = new_mode
            manager = getattr(self._agent.session, "approval_manager", None)
            if manager is not None:
                setter = getattr(manager, "set_execution_mode", None)
                if callable(setter):
                    setter(new_mode)
                else:
                    manager.execution_mode = new_mode

        # Turbo pairs Fast mode with Auto approval for fully autonomous runs.
        if raw == "turbo" or (payload.get("cycle") and new_mode == ExecutionMode.PLAN and self.config.approval == ApprovalPolicy.AUTO):
            self.config.approval = ApprovalPolicy.AUTO if raw == "turbo" else ApprovalPolicy.ON_REQUEST
            self._sync_approval_manager()
            await self._emit_policy_changed()
        elif new_mode == ExecutionMode.PLAN and self.config.approval == ApprovalPolicy.AUTO:
            # Leaving the turbo pairing returns to review-by-default without
            # clobbering an explicitly chosen policy such as YOLO.
            self.config.approval = ApprovalPolicy.ON_REQUEST
            self._sync_approval_manager()
            await self._emit_policy_changed()
        else:
            self._sync_approval_manager()

        data = {
            "execution_mode": new_mode.value,
            "label": new_mode.label,
            "summary": new_mode.summary,
        }
        await self.emit("mode_changed", data)
        await self.emit(
            "command_result",
            {"command": "set_mode", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_set_model(self, payload: dict[str, Any], rid: str | None) -> None:
        model = str(payload.get("model") or "").strip()
        if not model:
            await self.emit(
                "command_result",
                {"command": "set_model", "ok": False, "message": "Model name is required."},
                request_id=rid,
            )
            return

        self.config.model_name = model
        active_provider = self.config.providers.active_name
        if active_provider:
            active_cfg = self.config.providers.get(active_provider)
            if active_cfg is not None:
                active_cfg.model = model
        if self._agent and self._agent.session:
            cm = getattr(self._agent.session, "context_manager", None)
            if cm is not None and hasattr(cm, "_model_name"):
                cm._model_name = model
        persisted = False
        warning: str | None = None
        if payload.get("persist", True):
            try:
                save_model_name(model, cwd=self.config.cwd)
                persisted = True
            except Exception as exc:
                warning = f"Model changed for this session, but could not be saved: {exc}"

        data = {"model": model, "persisted": persisted, "warning": warning}
        await self.emit("model_changed", data)
        await self.emit(
            "command_result",
            {"command": "set_model", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_set_provider(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        provider = str(payload.get("provider") or "").strip().lower()
        if not provider:
            await self.emit(
                "command_result",
                {"command": "set_provider", "ok": False, "message": "Provider is required."},
                request_id=rid,
            )
            return

        wizard = SetupWizard(self.config)
        defaults = wizard.select_provider_defaults(provider)
        base_url = str(payload.get("base_url") or "").strip() or defaults.get("base_url", "")
        api_key = str(payload.get("api_key") or "").strip()
        model = str(payload.get("model") or "").strip() or self.config.model_name

        # If already stored, switch active profile using existing stored creds when api_key omitted.
        existing = self.config.providers.get(provider)
        if not api_key and existing and existing.api_key:
            api_key = existing.api_key
        if not api_key:
            from config.keyring_store import load_credential

            api_key = load_credential(provider, "api_key") or ""
            base_url = base_url or load_credential(provider, "base_url") or ""
            if not payload.get("model"):
                stored_model = load_credential(provider, "model")
                if stored_model:
                    model = stored_model

        if not base_url:
            await self.emit(
                "command_result",
                {
                    "command": "set_provider",
                    "ok": False,
                    "message": f"Base URL is required for provider '{provider}'.",
                },
                request_id=rid,
            )
            return

        if not api_key and provider not in {"ollama", "lmstudio"}:
            await self.emit(
                "command_result",
                {
                    "command": "set_provider",
                    "ok": False,
                    "message": f"No API key configured for '{provider}'. Run `kryth setup` or provide an API key.",
                },
                request_id=rid,
            )
            return

        wizard.save_setup(
            provider=provider,
            base_url=base_url,
            api_key=api_key,
            model=model,
        )
        # Re-open agent client if needed so base_url/api_key changes take effect cleanly
        await self._reactivate_agent_client()

        await self.emit("state_snapshot", self._build_state_snapshot())
        await self.emit(
            "command_result",
            {
                "command": "set_provider",
                "ok": True,
                "data": {"provider": provider, "model": self.config.model_name},
            },
            request_id=rid,
        )

    async def _handle_set_thinking(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        option = str(payload.get("option") or "").lower().strip()
        if not option and "enabled" in payload:
            option = "on" if payload.get("enabled") else "none"
        reasoning = self.config.reasoning
        if option in {"on", "show"}:
            reasoning.enabled = True
            reasoning.visible = True
        elif option == "hide":
            reasoning.visible = False
        elif option in {"off", "none"}:
            reasoning.enabled = False
            reasoning.visible = False
        elif option in {"minimal", "low", "medium", "high"}:
            reasoning.enabled = True
            reasoning.visible = True
            reasoning.effort = option  # type: ignore[assignment]
            reasoning.max_tokens = None
        else:
            await self.emit(
                "command_result",
                {
                    "command": "set_thinking",
                    "ok": False,
                    "message": (
                        f"Unknown thinking option: {option}. "
                        "Use on, off, minimal, low, medium, high, none."
                    ),
                },
                request_id=rid,
            )
            return

        data = {
            "enabled": reasoning.enabled,
            "visible": reasoning.visible,
            "effort": reasoning.effort,
            "max_tokens": reasoning.max_tokens,
        }
        await self.emit("thinking_changed", data)
        await self.emit(
            "command_result",
            {"command": "set_thinking", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_browser_action(self, payload: dict[str, Any], rid: str | None) -> None:
        action = str(payload.get("action") or payload.get("command") or "").strip().lower()
        params = payload.get("params")
        if not isinstance(params, dict):
            params = {k: v for k, v in payload.items() if k not in {"action", "command", "id"}}
        try:
            from tools.browser.patchright_engine.adapter import adapt_action, adapt_result

            engine = await self.ensure_browser_ready(params.get("cdp_ws_url"))
            engine_action, engine_params = adapt_action(action, params or {})
            raw = await engine.execute(engine_action, engine_params, request_id=rid)
            result = adapt_result(action, raw if isinstance(raw, dict) else None)
        except Exception as exc:
            await self.emit(
                "command_result",
                {
                    "command": "browser_action",
                    "ok": False,
                    "message": f"{type(exc).__name__}: {exc}",
                    "data": {"action": action, "request_id": rid},
                },
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {
                "command": "browser_action",
                "ok": bool(result.get("ok")),
                "message": result.get("message", ""),
                "data": result,
            },
            request_id=rid,
        )

    async def _handle_set_cwd(self, payload: dict[str, Any], rid: str | None) -> None:
        if self._turn_task and not self._turn_task.done():
            await self.emit(
                "command_result",
                {
                    "command": "set_cwd",
                    "ok": False,
                    "message": "Cannot switch working directory while a turn is running.",
                },
                request_id=rid,
            )
            return

        raw_path = str(payload.get("cwd") or "").strip()
        if not raw_path:
            await self.emit(
                "command_result",
                {"command": "set_cwd", "ok": False, "message": "Directory path is required."},
                request_id=rid,
            )
            return

        target = Path(raw_path).expanduser()
        if not target.is_absolute():
            target = self.config.cwd / target
        target = target.resolve()
        if target.exists() and target.is_dir():
            target = _resolve_workspace_root(target)

        if not target.exists() or not target.is_dir():
            await self.emit(
                "command_result",
                {
                    "command": "set_cwd",
                    "ok": False,
                    "message": f"Directory does not exist: {target}",
                },
                request_id=rid,
            )
            return

        if is_system_workspace_root(target):
            await self.emit(
                "command_result",
                {
                    "command": "set_cwd",
                    "ok": False,
                    "message": (
                        "That folder is a system directory and can't be used as a "
                        "project. Choose a project folder instead."
                    ),
                },
                request_id=rid,
            )
            return

        # Save current session before switching workspace
        if self._agent and self._agent.session and self._agent.session.turns:
            self._agent.session.save_checkpoint()

        prev_mode = self.config.execution_mode
        prev_approval = self.config.approval
        prev_model = self.config.model_name

        if self._agent is not None:
            await self._agent.__aexit__(None, None, None)
            self._agent = None

        new_config = load_config(cwd=target)
        if prev_model:
            new_config.model_name = prev_model
        new_config.execution_mode = prev_mode
        new_config.approval = prev_approval
        self.config = new_config
        # Drop the browser engine so upload/download roots follow the new cwd.
        engine = getattr(self, "_browser_engine", None)
        if engine is not None:
            try:
                await engine.shutdown()
            except Exception:
                pass
            self._browser_engine = None
            self._browser_engine_cwd = None
        self._context_tokens = 0
        self._context_state = None
        self._turn_tokens = 0
        self._last_turn_tokens = 0

        await self._open_agent(resume=None)
        self._schedule_warmup_watch()
        snap = self._build_state_snapshot()
        await self.emit(
            "cwd_changed",
            {
                "cwd": snap["cwd"],
                "workspace_name": snap["workspace_name"],
                "git_branch": snap["git_branch"],
            },
        )
        await self.emit("state_snapshot", snap)
        await self.emit(
            "command_result",
            {"command": "set_cwd", "ok": True, "data": snap},
            request_id=rid,
        )

    async def _handle_list_sessions(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        store = self._agent.session.store if self._agent and self._agent.session else SessionStore()
        every = bool(payload.get("all", False))
        sessions = store.list(None if every else self.config.cwd)
        self._listed_sessions = sessions
        current_id = (
            self._agent.session.session_id
            if self._agent and self._agent.session
            else ""
        )
        items = [
            {
                "session_id": meta.session_id,
                "short_id": meta.short_id,
                "title": meta.title,
                "cwd": meta.cwd,
                "model": meta.model,
                "turns": meta.turns,
                "message_count": meta.message_count,
                "created_at": meta.created_at.isoformat(),
                "updated_at": meta.updated_at.isoformat(),
                "current": meta.session_id == current_id,
            }
            for meta in sessions
        ]
        await self.emit(
            "command_result",
            {"command": "list_sessions", "ok": True, "data": {"sessions": items, "all": every}},
            request_id=rid,
        )

    async def _handle_get_session_history(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        session = self._agent.session if self._agent else None
        store = session.store if session else SessionStore()

        requested_sid = str(payload.get("session_id") or "").strip()
        checkpoint_id = payload.get("checkpoint_id")
        include_system = bool(payload.get("include_system", False))
        try:
            raw_limit = payload.get("limit") or payload.get("page_size") or 50
            limit = max(1, min(int(raw_limit), 200))
        except (TypeError, ValueError):
            limit = 50
        try:
            raw_offset = payload.get("offset")
            if raw_offset is not None:
                offset = max(0, int(raw_offset))
            elif payload.get("page") is not None:
                offset = max(0, int(payload["page"])) * limit
            else:
                offset = 0
        except (TypeError, ValueError):
            offset = 0
        from_end = bool(payload.get("from_end", False))

        resolved_id: str | None = None
        short_id = ""
        normalized: list[dict[str, Any]] = []

        if not requested_sid or (session is not None and requested_sid in {session.session_id, session.short_id}):
            if session is not None:
                resolved_id = session.session_id
                short_id = session.short_id
                if checkpoint_id:
                    record = store.load(session.session_id, str(checkpoint_id))
                    raw_messages = record.messages if record else []
                elif session.context_manager is not None:
                    raw_messages = [
                        {
                            "role": m.role,
                            "content": m.content or "",
                            "tool_calls": m.tool_calls or [],
                            "tool_call_id": getattr(m, "tool_call_id", None),
                            "name": getattr(m, "name", None),
                            "reasoning": getattr(m, "reasoning", "") or "",
                        }
                        for m in session.context_manager.history
                    ]
                else:
                    raw_messages = []
            else:
                raw_messages = []
        else:
            resolved_id = store.resolve(requested_sid, self.config.cwd)
            if resolved_id is None:
                await self.emit(
                    "command_result",
                    {
                        "command": "get_session_history",
                        "ok": False,
                        "message": f"No such session: {requested_sid}",
                    },
                    request_id=rid,
                )
                return
            record = store.load(resolved_id, str(checkpoint_id) if checkpoint_id else None)
            if record is None:
                await self.emit(
                    "command_result",
                    {
                        "command": "get_session_history",
                        "ok": False,
                        "message": f"Could not load transcript for session {resolved_id[:8]}",
                    },
                    request_id=rid,
                )
                return
            short_id = record.meta.short_id
            raw_messages = record.messages

        for idx, msg in enumerate(raw_messages):
            role = str(msg.get("role") or "")
            if not include_system and role == "system":
                continue
            raw_tool_calls = msg.get("tool_calls") or []
            tool_call_names = [
                tc.get("function", {}).get("name", "tool") if isinstance(tc, dict) else str(tc)
                for tc in raw_tool_calls
            ]
            normalized.append(
                {
                    "index": idx,
                    "role": role,
                    "content": str(msg.get("content") or ""),
                    "reasoning": str(msg.get("reasoning") or msg.get("reasoning_content") or ""),
                    "tool_calls": tool_call_names,
                    "tool_call_id": msg.get("tool_call_id"),
                    "name": msg.get("name"),
                }
            )

        total = len(normalized)
        if from_end and payload.get("offset") is None:
            start = max(0, total - limit)
        else:
            start = min(offset, total)
        end = min(start + limit, total)
        page_items = normalized[start:end]
        has_more = end < total

        await self.emit(
            "command_result",
            {
                "command": "get_session_history",
                "ok": True,
                "data": {
                    "session_id": resolved_id or "",
                    "short_id": short_id,
                    "service_epoch": self.service_epoch,
                    "total": total,
                    "offset": start,
                    "limit": limit,
                    "has_more": has_more,
                    "next_offset": end if has_more else None,
                    "items": page_items,
                    "messages": page_items,
                },
            },
            request_id=rid,
        )

    async def _guard_idle(self, command: str, rid: str | None) -> bool:
        if self._turn_task and not self._turn_task.done():
            await self.emit(
                "command_result",
                {
                    "command": command,
                    "ok": False,
                    "message": f"Cannot run '{command}' while a turn is active. Interrupt first.",
                },
                request_id=rid,
            )
            return False
        return True

    async def _handle_resume_session(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        async with self._session_lock:
            if not await self._guard_idle("resume_session", rid):
                return
            if self._agent is None or self._agent.session is None:
                await self.emit(
                    "command_result",
                    {"command": "resume_session", "ok": False, "message": "Agent session is not initialized yet."},
                    request_id=rid,
                )
                return
            session = self._agent.session
            query = str(payload.get("session_id") or "").strip()
            checkpoint_id = payload.get("checkpoint_id")

            if not query:
                await self.emit(
                    "command_result",
                    {"command": "resume_session", "ok": False, "message": "Session ID is required."},
                    request_id=rid,
                )
                return

            # Support numeric 1-based index from last listing just like legacy REPL.
            resolved_id: str | None = None
            if query.isdigit() and self._listed_sessions:
                idx = int(query) - 1
                if 0 <= idx < len(self._listed_sessions):
                    resolved_id = self._listed_sessions[idx].session_id
            if resolved_id is None:
                resolved_id = session.store.resolve(query, self.config.cwd)

            if resolved_id is None:
                await self.emit(
                    "command_result",
                    {"command": "resume_session", "ok": False, "message": f"No such session: {query}"},
                    request_id=rid,
                )
                return

            if resolved_id == session.session_id and not checkpoint_id:
                await self.emit(
                    "command_result",
                    {"command": "resume_session", "ok": True, "message": "Already in that session."},
                    request_id=rid,
                )
                return

            if session.turns:
                session.save_checkpoint()

            record = session.resume(resolved_id, checkpoint_id=checkpoint_id)
            if record is None:
                await self.emit(
                    "command_result",
                    {
                        "command": "resume_session",
                        "ok": False,
                        "message": f"Could not read session {resolved_id[:8]}",
                    },
                    request_id=rid,
                )
                return

            self._context_tokens = (
                session.context_manager._latest_usage.prompt_tokens
                if session.context_manager
                else 0
            )
            self._context_state = "ok" if self._context_tokens else None
            self._sync_plan_from_agent()
            snap = self._build_state_snapshot()
            await self.emit(
                "session_switched",
                {
                    "action": "resumed",
                    **snap,
                },
            )
            await self.emit(
                "command_result",
                {"command": "resume_session", "ok": True, "data": snap},
                request_id=rid,
            )

    async def _handle_delete_session(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        if self._agent is None or self._agent.session is None:
            await self.emit(
                "command_result",
                {"command": "delete_session", "ok": False, "message": "Agent session is not initialized yet."},
                request_id=rid,
            )
            return
        session = self._agent.session
        query = str(payload.get("session_id") or "").strip()
        resolved_id: str | None = None
        if query.isdigit() and self._listed_sessions:
            idx = int(query) - 1
            if 0 <= idx < len(self._listed_sessions):
                resolved_id = self._listed_sessions[idx].session_id
        if resolved_id is None:
            resolved_id = session.store.resolve(query, self.config.cwd)
        if resolved_id is None:
            await self.emit(
                "command_result",
                {"command": "delete_session", "ok": False, "message": f"No such session: {query}"},
                request_id=rid,
            )
            return
        if resolved_id == session.session_id:
            await self.emit(
                "command_result",
                {
                    "command": "delete_session",
                    "ok": False,
                    "message": "Cannot delete the currently active session.",
                },
                request_id=rid,
            )
            return
        deleted = session.store.delete(resolved_id)
        await self.emit(
            "command_result",
            {
                "command": "delete_session",
                "ok": deleted,
                "data": {"session_id": resolved_id},
                "message": (
                    f"Deleted session {resolved_id[:8]}"
                    if deleted
                    else f"Could not delete {resolved_id[:8]}"
                ),
            },
            request_id=rid,
        )

    async def _handle_clear_session(self, rid: str | None) -> None:
        async with self._session_lock:
            if not await self._guard_idle("clear_session", rid):
                return
            if self._agent is None or self._agent.session is None:
                await self.emit(
                    "command_result",
                    {"command": "clear_session", "ok": False, "message": "Agent session is not initialized yet."},
                    request_id=rid,
                )
                return
            session = self._agent.session
            if session.turns:
                session.save_checkpoint()
            previous = session.short_id
            saved = session.store.exists(session.session_id)
            session.reset()
            self._context_tokens = 0
            self._context_state = "unavailable"
            self._turn_tokens = 0
            self._last_turn_tokens = 0
            self._plan_snapshot = {}

            snap = self._build_state_snapshot()
            await self.emit(
                "session_switched",
                {
                    "action": "cleared",
                    "previous_short_id": previous,
                    "previous_saved": saved,
                    **snap,
                },
            )
            await self.emit("plan_updated", {})
            await self.emit(
                "command_result",
                {"command": "clear_session", "ok": True, "data": snap},
                request_id=rid,
            )

    async def _handle_list_checkpoints(self, rid: str | None) -> None:
        if self._agent is None or self._agent.session is None:
            await self.emit(
                "command_result",
                {"command": "list_checkpoints", "ok": False, "message": "Agent session is not initialized yet."},
                request_id=rid,
            )
            return
        checkpoints = self._agent.session.checkpoints()
        items = [
            {
                "id": cp.id,
                "label": cp.label,
                "turn": cp.turn,
                "message_count": cp.message_count,
                "created_at": cp.created_at.isoformat(),
                "auto": cp.auto,
            }
            for cp in checkpoints
        ]
        await self.emit(
            "command_result",
            {"command": "list_checkpoints", "ok": True, "data": {"checkpoints": items}},
            request_id=rid,
        )

    async def _handle_save_checkpoint(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        if self._agent is None or self._agent.session is None:
            await self.emit(
                "command_result",
                {"command": "save_checkpoint", "ok": False, "message": "Agent session is not initialized yet."},
                request_id=rid,
            )
            return
        session = self._agent.session
        if not self.config.session.enabled:
            await self.emit(
                "command_result",
                {
                    "command": "save_checkpoint",
                    "ok": False,
                    "message": "Session saving is disabled in your config.",
                },
                request_id=rid,
            )
            return
        label = str(payload.get("label") or "").strip() or None
        cp = session.save_checkpoint(label=label, auto=False)
        if cp is None and (
            session.context_manager is None or session.context_manager.message_count == 0
        ):
            # No transcript yet: still allow a workspace-only checkpoint so the
            # Memory page can snapshot files before the first chat turn.
            try:
                from datetime import datetime

                session.updated_at = datetime.now()
                messages = (
                    session.context_manager.export_messages()
                    if session.context_manager is not None
                    else []
                )
                cp = session.store.save(
                    session.meta(),
                    messages,
                    label=label,
                    auto=False,
                    max_checkpoints=self.config.session.max_checkpoints,
                )
                shadow = getattr(session, "shadow_git", None)
                if shadow is not None:
                    commit = shadow.snapshot(label=cp.label)
                    if commit:
                        shadow.map_checkpoint(cp.id, commit)
            except Exception:
                cp = None
        if cp is None:
            await self.emit(
                "command_result",
                {"command": "save_checkpoint", "ok": False, "message": "Could not write checkpoint."},
                request_id=rid,
            )
            return
        data = {
            "id": cp.id,
            "label": cp.label,
            "message_count": cp.message_count,
            "session_short_id": session.short_id,
        }
        await self.emit("checkpoint_saved", data)
        await self.emit(
            "command_result",
            {"command": "save_checkpoint", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_rewind_checkpoint(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        async with self._session_lock:
            if not await self._guard_idle("rewind_checkpoint", rid):
                return
            if self._agent is None or self._agent.session is None:
                await self.emit(
                    "command_result",
                    {"command": "rewind_checkpoint", "ok": False, "message": "Agent session is not initialized yet."},
                    request_id=rid,
                )
                return
            session = self._agent.session
            query = str(payload.get("checkpoint_id") or "").strip()
            checkpoints = session.checkpoints()
            target = None
            if query.isdigit():
                idx = int(query) - 1
                if 0 <= idx < len(checkpoints):
                    target = checkpoints[idx]
            if target is None:
                target = next(
                    (cp for cp in checkpoints if cp.id.startswith(query)),
                    None,
                )
            if target is None:
                await self.emit(
                    "command_result",
                    {"command": "rewind_checkpoint", "ok": False, "message": f"No such checkpoint: {query}"},
                    request_id=rid,
                )
                return

            record = session.store.load(session.session_id, target.id)
            if record is None:
                await self.emit(
                    "command_result",
                    {
                        "command": "rewind_checkpoint",
                        "ok": False,
                        "message": f"Could not read checkpoint {target.id}",
                    },
                    request_id=rid,
                )
                return

            workspace_restored = False
            try:
                shadow = getattr(session, "shadow_git", None)
                commit = None
                if shadow is not None and hasattr(shadow, "get_commit"):
                    commit = shadow.get_commit(target.id)
                if commit and shadow is not None and hasattr(shadow, "restore"):
                    workspace_restored = bool(shadow.restore(commit))
            except Exception:
                workspace_restored = False
            session.restore(record)
            session.save_checkpoint(label=f"rewound to {target.label}", auto=False)
            snap = {**self._build_state_snapshot(), "workspace_restored": workspace_restored}
            await self.emit(
                "session_switched",
                {"action": "rewound", "checkpoint_label": target.label, **snap},
            )
            await self.emit(
                "command_result",
                {"command": "rewind_checkpoint", "ok": True, "data": snap},
                request_id=rid,
            )

    async def _handle_compact_context(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        async with self._session_lock:
            if not await self._guard_idle("compact_context", rid):
                return
            if self._agent is None or self._agent.session is None:
                await self.emit(
                    "command_result",
                    {"command": "compact_context", "ok": False, "message": "Agent session is not initialized yet."},
                    request_id=rid,
                )
                return
            session = self._agent.session
            cm = session.context_manager
            if cm is None or cm.message_count == 0:
                await self.emit(
                    "command_result",
                    {
                        "command": "compact_context",
                        "ok": False,
                        "message": "Nothing to compact — conversation is empty.",
                    },
                    request_id=rid,
                )
                return

            instructions = str(payload.get("instructions") or payload.get("focus") or "").strip() or None
            supervisor = getattr(session, "development_supervisor", None)
            raw_task_snapshot = dict(supervisor.state.get("task_checkpoint") or {}) if supervisor else {}
            resume_summary = supervisor.resume_summary() if supervisor and hasattr(supervisor, "resume_summary") else ""
            shadow_git = getattr(session, "shadow_git", None)
            shadow_head = shadow_git.current_head() if shadow_git and hasattr(shadow_git, "current_head") else None
            if shadow_head and "Pin shadow git SHA" not in resume_summary:
                resume_summary = f"{resume_summary} Pin shadow git SHA {shadow_head}.".strip()
            task_snapshot = {
                **raw_task_snapshot,
                "resume_summary": resume_summary,
                **({"shadow_git_checkpoint": shadow_head} if shadow_head else {}),
            }
            compactor = ChatCompactor(session.client, self.config)
            result = await compactor.compact(
                cm,
                preservation_instructions=instructions,
                task_snapshot=task_snapshot if (raw_task_snapshot.get("task_id") or shadow_head or resume_summary) else None,
            )
            if not result.succeeded:
                await self.emit(
                    "command_result",
                    {
                        "command": "compact_context",
                        "ok": False,
                        "message": result.error or "Compaction failed.",
                    },
                    request_id=rid,
                )
                return

            context_window = self.config.effective_context_window
            prev_util = result.previous_estimate / context_window if context_window else 0.0
            compaction_data = {
                "previous_estimate": result.previous_estimate,
                "new_estimate": result.new_estimate,
                "previous_utilization": prev_util,
                "new_utilization": result.new_utilization,
                "messages_compacted": result.messages_compacted,
                "messages_preserved": result.messages_preserved,
            }
            self._context_tokens = result.new_estimate
            self._context_state = "ok"
            await self.emit("compaction_done", compaction_data)
            await self.emit(
                "command_result",
                {"command": "compact_context", "ok": True, "data": compaction_data},
                request_id=rid,
            )

    async def _handle_list_tools(self, rid: str | None) -> None:
        tools = self._agent.session.tool_registry.get_tools() if self._agent and self._agent.session else []
        items = [
            {
                "name": tool.name,
                "kind": tool.kind.value,
                "description": (tool.description.strip().splitlines()[0] if tool.description else ""),
            }
            for tool in sorted(tools, key=lambda t: t.name)
        ]
        await self.emit(
            "command_result",
            {"command": "list_tools", "ok": True, "data": {"tools": items}},
            request_id=rid,
        )

    async def _handle_list_mcp(self, rid: str | None) -> None:
        mgr = (
            self._agent.session.mcp_manager
            if self._agent and self._agent.session
            else None
        )
        clients = mgr.clients if mgr else []
        by_name = {client.name: client for client in clients}
        telemetry: dict[str, dict[str, Any]] = {}
        if mgr is not None and hasattr(mgr, "get_catalog_summary"):
            try:
                telemetry = {str(row["name"]): row for row in mgr.get_catalog_summary()}
            except Exception:
                telemetry = {}
        configured = getattr(self.config, "mcp_servers", {}) or {}
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for name, cfg in configured.items():
            seen.add(name)
            client = by_name.get(name)
            extra = telemetry.get(name, {})
            status_value = (
                client.status.value
                if client
                else ("disabled" if not getattr(cfg, "enabled", True) else "disconnected")
            )
            items.append(
                {
                    "name": name,
                    "enabled": bool(getattr(cfg, "enabled", True)),
                    "transport": str(getattr(cfg, "transport", "auto")),
                    "command": getattr(cfg, "command", None),
                    "args": list(getattr(cfg, "args", []) or []),
                    "url": getattr(cfg, "url", None),
                    "status": status_value,
                    "tools": len(client.tools) if client else len(extra.get("discovered_tools") or []) if extra.get("cached") else 0,
                    "connected": bool(extra.get("connected", status_value == "connected")),
                    "cached": bool(extra.get("cached", False)),
                    "idle_timeout_sec": int(extra.get("idle_timeout_sec", getattr(cfg, "idle_timeout_sec", 300)) or 300),
                    "idle_remaining_sec": extra.get("idle_remaining_sec"),
                    "last_used_at": extra.get("last_used_at"),
                    "env_keys": list(extra.get("env_keys", sorted((getattr(cfg, "env", {}) or {}).keys()))),
                    "last_error": extra.get("last_error"),
                    "auth_required": bool(extra.get("auth_required", False)),
                    "auth_type": extra.get("auth_type"),
                    "authenticated": bool(extra.get("authenticated", False)),
                    "description": (
                        f"{extra.get('transport', getattr(cfg, 'transport', 'auto'))} server"
                    ),
                }
            )
        for client in clients:
            if client.name in seen:
                continue
            extra = telemetry.get(client.name, {})
            items.append(
                {
                    "name": client.name,
                    "enabled": True,
                    "transport": "auto",
                    "command": None,
                    "args": [],
                    "url": None,
                    "status": client.status.value,
                    "tools": len(client.tools),
                    "connected": bool(extra.get("connected", client.status.value == "connected")),
                    "idle_timeout_sec": int(extra.get("idle_timeout_sec", 300) or 300),
                    "idle_remaining_sec": extra.get("idle_remaining_sec"),
                    "last_used_at": extra.get("last_used_at"),
                    "env_keys": list(extra.get("env_keys", sorted((client.config.env or {}).keys()))),
                    "last_error": extra.get("last_error"),
                }
            )
        if mgr is not None and hasattr(mgr, "active_stdio_count"):
            active_stdio = int(mgr.active_stdio_count())
        else:
            active_stdio = sum(1 for c in clients if str(getattr(c.status, "value", "")) == "connected")
        pool = {
            "active_stdio": active_stdio,
            "max_active_mcp_servers": int(getattr(self.config, "max_active_mcp_servers", 3) or 3),
            "default_idle_timeout_sec": int(getattr(self.config, "mcp_idle_timeout_sec", 300) or 300),
        }
        from kryth.bridge.canonical import canonical_mcp, dedupe_canonical

        canonical_items, merge_conflicts = dedupe_canonical(
            canonical_mcp(item) for item in items
        )
        await self.emit(
            "command_result",
            {
                "command": "list_mcp",
                "ok": True,
                "data": {
                    "clients": canonical_items,
                    "pool": pool,
                    "conflicts": merge_conflicts,
                },
            },
            request_id=rid,
        )

    def _provider_catalog_item(self, provider_id: str) -> dict[str, Any] | None:
        from config.provider_catalog import catalog_provider

        item = catalog_provider(provider_id)
        if item is None:
            return None
        return dict(item)

    @staticmethod
    def _mask_api_key(key: str) -> str:
        """Return a safe masked key status (never expose the raw secret)."""
        clean = str(key or "").strip()
        if not clean:
            return ""
        if len(clean) <= 4:
            return "••••"
        prefix = ""
        for candidate in ("nvapi-", "sk-", "gsk_", "xai-", "AIza", "sk_", "pk_"):
            if clean.startswith(candidate) and len(clean) > len(candidate) + 4:
                prefix = candidate
                break
        if not prefix:
            if "-" in clean[:12]:
                prefix = clean.split("-", 1)[0] + "-"
            else:
                prefix = clean[:3]
        return f"{prefix}...{clean[-4:]}"

    def _provider_key_and_source(
        self,
        provider_id: str,
        payload: dict[str, Any],
    ) -> tuple[str, str, str]:
        from config.keyring_store import load_credential
        from config.provider_catalog import catalog_provider

        ui_key = str(payload.get("api_key") or payload.get("apiKey") or "").strip()
        if ui_key:
            return ui_key, "saved", "Saved in keyring"

        stored = str(load_credential(provider_id, "api_key") or "").strip()
        if stored:
            return stored, "saved", "Saved in keyring"

        catalog = catalog_provider(provider_id) or {}
        env_name = str(catalog.get("env_var") or "")
        env_key = os.getenv(env_name).strip() if env_name and os.getenv(env_name) else ""
        if env_key:
            return env_key, "env", f"From env: {env_name}"

        existing = self.config.providers.get(provider_id)
        project_key = str(getattr(existing, "api_key", "") or getattr(self.config, "api_key", "") or "").strip()
        if project_key:
            return project_key, "project", "Project config"
        return "", "none", "No key"

    async def _provider_merge_models(
        self,
        provider_id: str,
        protocol: str,
        base_url: str,
        api_key: str,
    ) -> tuple[list[dict[str, Any]], str]:
        from config.provider_catalog import catalog_provider
        from config.provider_models import (
            discover_models,
            enrich_models,
            load_metadata_cache,
            refresh_metadata_cache,
        )
        from config.provider_store import ProviderModelStore

        catalog = catalog_provider(provider_id) or {}
        defaults = list(catalog.get("default_models") or [])
        live_ids, live_ok = await discover_models(provider_id, protocol, base_url, api_key)
        source = "live" if live_ok and live_ids else "fallback"
        model_ids = live_ids if live_ok and live_ids else defaults

        metadata = load_metadata_cache()
        # Model metadata is optional enrichment. Never block provider setup on
        # the remote metadata fetch; refresh it in the background instead.
        import asyncio

        tasks = getattr(self, "_metadata_refresh_tasks", None)
        if tasks is None:
            tasks = set()
            self._metadata_refresh_tasks = tasks
        if not any(not pending.done() for pending in tasks):
            task = asyncio.create_task(refresh_metadata_cache())
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        enriched = enrich_models(model_ids, metadata)
        store = ProviderModelStore()
        return store.merge_models(provider_id, enriched, source=source), source

    async def _reactivate_agent_client(self) -> None:
        """Rebuild the live LLM client so provider/model changes apply to the next turn."""
        if not (self._agent and getattr(self._agent, "session", None)):
            return
        try:
            from client.llm_client import LLMClient

            session = self._agent.session
            old_client = session.client
            new_client = LLMClient(config=self.config)
            session.client = new_client
            if getattr(session, "chat_compactor", None) is not None:
                session.chat_compactor.client = new_client
            cm = getattr(session, "context_manager", None)
            if cm is not None:
                if hasattr(cm, "_model_name"):
                    cm._model_name = self.config.model_name
                try:
                    cm._capabilities = self.config.model_capabilities
                except Exception:
                    pass
            self._refresh_live_system_prompt()
            if old_client:
                await old_client.close()
        except Exception:
            logger.debug("LLM client re-activation failed", exc_info=True)

    @staticmethod
    def _derive_provider_status(
        configured: bool,
        key_source: str,
        connection: dict[str, Any] | None,
    ) -> str:
        """Honest provider status: `connected` only after a real check passed.

        - `connected`    → last provider.testConnection/saveKey probe succeeded
        - `error`        → last probe failed (real error kept in `connection.error`)
        - `untested`     → credentials exist but no check has run yet
        - `disconnected` → no credentials at all
        """
        if connection is not None:
            return "connected" if connection.get("ok") else "error"
        if not configured:
            return "disconnected"
        # Credentials exist but no real check has run yet — never claim
        # "connected" for an untested provider (env keys included).
        return "untested"

    async def _handle_provider_list(self, rid: str | None) -> None:
        from config.provider_store import ProviderModelStore
        from config.keyring_store import load_credential
        from config.provider_catalog import PROVIDER_CATALOG

        store = ProviderModelStore()
        items: list[dict[str, Any]] = []
        active_provider_id = str(self.config.providers.active_name or "").strip().lower()
        active_model_id = str(self.config.model_name or "").strip()
        for provider_id, catalog in PROVIDER_CATALOG.items():
            api_key, key_source, key_source_label = self._provider_key_and_source(provider_id, {})
            base_url = str(load_credential(provider_id, "base_url") or catalog["base_url"])
            models = store.list_models(provider_id)
            if not models and (api_key or catalog["is_local"]):
                models, _merge_source = await self._provider_merge_models(
                    provider_id,
                    catalog["protocol"],
                    base_url,
                    api_key,
                )
            elif not models:
                from config.provider_models import enrich_models, load_metadata_cache

                fallback = enrich_models(
                    list(catalog["default_models"]),
                    load_metadata_cache(),
                )
                models = store.merge_models(provider_id, fallback, source="fallback")
            is_active = provider_id == active_provider_id
            if is_active and active_model_id and not any(
                str(model.get("model_id") or "") == active_model_id for model in models
            ):
                models = [
                    *models,
                    {
                        "model_id": active_model_id,
                        "name": active_model_id,
                        "enabled": True,
                        "source": "active",
                    },
                ]
            enabled_count = sum(1 for model in models if model["enabled"])
            setting = store.provider_setting(provider_id)
            configured = bool(api_key) or bool(catalog["is_local"])
            connection = store.connection_status(provider_id)
            items.append(
                {
                    "id": provider_id,
                    "name": catalog["name"],
                    "protocol": catalog["protocol"],
                    "base_url": base_url,
                    "env_var": catalog["env_var"],
                    "get_api_key_url": catalog["get_api_key_url"],
                    "has_free_tier": catalog["has_free_tier"],
                    "is_local": catalog["is_local"],
                    "default_models": catalog["default_models"],
                    "status": self._derive_provider_status(configured, key_source, connection),
                    "key_source": key_source,
                    "key_source_label": key_source_label,
                    "masked_api_key": self._mask_api_key(api_key),
                    "hasKey": bool(api_key),
                    "connection": connection,
                    "configured": configured,
                    "active": is_active,
                    "active_model": active_model_id if is_active else "",
                    "connected": bool(connection and connection.get("ok")),
                    "enabled": setting["enabled"],
                    "auto_enable_new": setting["auto_enable_new"],
                    "enabled_model_count": enabled_count,
                    "models": models,
                }
            )

        for custom in store.list_custom_providers():
            provider_id = str(custom["id"])
            api_key, key_source, key_source_label = self._provider_key_and_source(provider_id, {})
            models = store.list_models(provider_id)
            is_active = provider_id == active_provider_id
            connection = store.connection_status(provider_id)
            items.append(
                {
                    "id": provider_id,
                    "name": custom["name"],
                    "protocol": custom["protocol"],
                    "base_url": custom["base_url"],
                    "env_var": None,
                    "get_api_key_url": None,
                    "has_free_tier": False,
                    "is_local": False,
                    "default_models": [],
                    "status": self._derive_provider_status(bool(api_key), key_source, connection),
                    "key_source": key_source,
                    "key_source_label": key_source_label,
                    "masked_api_key": self._mask_api_key(api_key),
                    "hasKey": bool(api_key),
                    "connection": connection,
                    "configured": bool(api_key),
                    "active": is_active,
                    "active_model": active_model_id if is_active else "",
                    "connected": bool(connection and connection.get("ok")),
                    "enabled": custom["enabled"],
                    "auto_enable_new": custom["auto_enable_new"],
                    "enabled_model_count": sum(1 for model in models if model["enabled"]),
                    "models": models,
                    "is_custom": True,
                }
            )

        await self.emit(
            "command_result",
            {"command": "provider.list", "ok": True, "data": {"providers": items}},
            request_id=rid,
        )

    async def _handle_provider_save_key(self, payload: dict[str, Any], rid: str | None) -> None:
        import httpx
        from config.keyring_store import save_credential
        from config.provider_catalog import catalog_provider
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider_id") or payload.get("provider") or "").strip().lower()
        api_key = str(payload.get("apiKey") or payload.get("api_key") or "").strip()
        base_url = str(payload.get("baseUrl") or payload.get("base_url") or "").strip()
        if not provider_id:
            await self.emit("command_result", {"command": "provider.saveKey", "ok": False, "error": "Provider is required."}, request_id=rid)
            return

        catalog = catalog_provider(provider_id)
        protocol = str(payload.get("protocol") or (catalog or {}).get("protocol") or "openai-compat")
        name = str(payload.get("name") or (catalog or {}).get("name") or provider_id)
        base_url = base_url or str((catalog or {}).get("base_url") or "")
        if not api_key:
            api_key, _source, _label = self._provider_key_and_source(provider_id, payload)
        if not base_url:
            await self.emit("command_result", {"command": "provider.saveKey", "ok": False, "error": "Base URL is required."}, request_id=rid)
            return

        store = ProviderModelStore()
        store.save_provider(provider_id, name, protocol, base_url, is_custom=bool(payload.get("isCustom")))
        if api_key:
            save_credential(provider_id, "api_key", api_key)
        if base_url:
            save_credential(provider_id, "base_url", base_url)

        ok = bool(api_key or (catalog or {}).get("is_local"))
        status_code = 200 if ok else 401
        error: str | None = None
        latency_ms = 0

        async def probe_connection() -> tuple[bool, int | None, str | None, int]:
            import time

            started = time.monotonic()
            probe_ok = bool(api_key or (catalog or {}).get("is_local"))
            probe_status = 200 if probe_ok else 401
            probe_error: str | None = None
            if not probe_ok:
                return probe_ok, probe_status, probe_error, 0
            try:
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                async with httpx.AsyncClient(timeout=10.0) as client:
                    if protocol == "anthropic":
                        response = await client.post(
                            f"{base_url.rstrip('/')}/messages",
                            headers={**headers, "x-api-key": api_key, "anthropic-version": "2023-06-01"},
                            json={"model": str(payload.get("model") or (catalog or {}).get("default_models", ["claude-sonnet-4"])[0]), "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]},
                        )
                    elif protocol == "gemini":
                        model = str(payload.get("model") or (catalog or {}).get("default_models", ["gemini-2.5-flash"])[0])
                        response = await client.post(
                            f"{base_url.rstrip('/')}/models/{model}:generateContent?key={api_key}",
                            headers={"Content-Type": "application/json"},
                            json={"contents": [{"parts": [{"text": "ping"}]}]},
                        )
                    elif protocol == "openai-responses":
                        model = str(payload.get("model") or (catalog or {}).get("default_models", ["gpt-4o-mini"])[0])
                        response = await client.post(
                            f"{base_url.rstrip('/')}/responses",
                            headers=headers,
                            json={"model": model, "input": "ping", "max_output_tokens": 1, "stream": False},
                        )
                    else:
                        model = str(payload.get("model") or (catalog or {}).get("default_models", ["local-model"])[0])
                        response = await client.post(
                            f"{base_url.rstrip('/')}/chat/completions",
                            headers=headers,
                            json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1, "stream": False},
                        )
                    probe_status = response.status_code
                    probe_ok = 200 <= probe_status < 300
                    if not probe_ok:
                        if probe_status == 401:
                            probe_error = "401 Invalid API Key"
                        elif probe_status == 429:
                            probe_error = "429 Rate Limit / Quota Exhausted"
                        else:
                            probe_error = f"{probe_status} {response.text[:160]}".strip()
            except Exception as exc:
                probe_ok = False
                probe_error = f"Connection error: {type(exc).__name__}: {exc}"
            return probe_ok, probe_status, probe_error, int((time.monotonic() - started) * 1000)

        async def load_models() -> list[dict[str, Any]]:
            try:
                merged, _source = await self._provider_merge_models(provider_id, protocol, base_url, api_key)
                return merged
            except Exception:
                return []

        # Run the connection probe and model discovery together so provider
        # setup finishes well inside the renderer command timeout.
        (ok, status_code, error, latency_ms), models = await asyncio.gather(
            probe_connection(), load_models()
        )

        # Persist the real probe outcome so provider.list reports honest status.
        try:
            from config.provider_store import ProviderModelStore

            ProviderModelStore().set_connection_status(
                provider_id,
                ok,
                error=error,
                latency_ms=latency_ms,
                model_count=len([model for model in models if model["enabled"]]),
            )
        except Exception:
            logger.debug("Could not persist provider connection status", exc_info=True)

        if ok:
            model = str(payload.get("model") or "").strip()
            if not model:
                from config.keyring_store import load_credential

                model = str(load_credential(provider_id, "model") or "").strip()
            if not model:
                model = str((catalog or {}).get("default_models", [""])[0] or "")
            if not model:
                model = next(
                    (str(item.get("model_id")) for item in models if item.get("enabled") and item.get("model_id")),
                    "",
                )
            try:
                if model:
                    wizard = SetupWizard(self.config)
                    wizard.save_setup(
                        provider=provider_id,
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                    )
                await self._reactivate_agent_client()
                await self.emit("state_snapshot", self._build_state_snapshot())
            except Exception:
                logger.debug("Provider activation after saveKey failed", exc_info=True)

        await self.emit(
            "command_result",
            {
                "command": "provider.saveKey",
                "ok": ok,
                "data": {
                    "ok": ok,
                    "latencyMs": latency_ms,
                    "modelsCount": len([model for model in models if model["enabled"]]),
                    "models": models,
                    "maskedApiKey": self._mask_api_key(api_key),
                    "error": error,
                    "statusCode": status_code,
                },
            },
            request_id=rid,
        )

    async def _handle_provider_refresh_models(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.keyring_store import load_credential
        from config.provider_catalog import catalog_provider

        provider_id = str(payload.get("providerId") or payload.get("provider_id") or payload.get("provider") or "").strip().lower()
        if not provider_id:
            await self.emit("command_result", {"command": "provider.refreshModels", "ok": False, "error": "Provider is required."}, request_id=rid)
            return
        catalog = catalog_provider(provider_id) or {}
        base_url = str(payload.get("baseUrl") or payload.get("base_url") or load_credential(provider_id, "base_url") or catalog.get("base_url") or "")
        api_key, _source, _label = self._provider_key_and_source(provider_id, payload)
        protocol = str(payload.get("protocol") or catalog.get("protocol") or "openai-compat")

        models, source = await self._provider_merge_models(provider_id, protocol, base_url, api_key)
        await self.emit(
            "command_result",
            {"command": "provider.refreshModels", "ok": True, "data": {"providerId": provider_id, "source": source, "models": models}},
            request_id=rid,
        )

    async def _handle_provider_toggle_provider(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        enabled = bool(payload.get("enabled", True))
        if not provider_id:
            await self.emit("command_result", {"command": "provider.toggleProvider", "ok": False, "error": "Provider is required."}, request_id=rid)
            return
        ProviderModelStore().set_provider_enabled(provider_id, enabled)
        await self.emit(
            "command_result",
            {"command": "provider.toggleProvider", "ok": True, "data": {"providerId": provider_id, "enabled": enabled}},
            request_id=rid,
        )

    async def _handle_provider_set_auto_enable(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        enabled = bool(payload.get("enabled", True))
        if not provider_id:
            await self.emit("command_result", {"command": "provider.setAutoEnable", "ok": False, "error": "Provider is required."}, request_id=rid)
            return
        ProviderModelStore().set_auto_enable_new(provider_id, enabled)
        await self.emit(
            "command_result",
            {"command": "provider.setAutoEnable", "ok": True, "data": {"providerId": provider_id, "enabled": enabled}},
            request_id=rid,
        )

    async def _handle_provider_set_model_enabled(
        self,
        payload: dict[str, Any],
        rid: str | None,
        *,
        command: str = "provider.setModelEnabled",
    ) -> None:
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        model_id = str(payload.get("modelId") or payload.get("model_id") or "").strip()
        enabled = bool(payload.get("enabled", True))
        if not provider_id or not model_id:
            await self.emit("command_result", {"command": command, "ok": False, "error": "providerId and modelId are required."}, request_id=rid)
            return
        ProviderModelStore().set_model_enabled(provider_id, model_id, enabled)
        await self.emit(
            "command_result",
            {"command": command, "ok": True, "data": {"providerId": provider_id, "modelId": model_id, "enabled": enabled}},
            request_id=rid,
        )

    async def _handle_provider_remove_custom_model(
        self,
        payload: dict[str, Any],
        rid: str | None,
        *,
        command: str = "provider.removeCustomModel",
    ) -> None:
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        model_id = str(payload.get("modelId") or payload.get("model_id") or "").strip()
        if not provider_id or not model_id:
            await self.emit("command_result", {"command": command, "ok": False, "error": "providerId and modelId are required."}, request_id=rid)
            return
        ProviderModelStore().remove_custom_model(provider_id, model_id)
        await self.emit(
            "command_result",
            {
                "command": command,
                "ok": True,
                "data": {"providerId": provider_id, "modelId": model_id, "models": ProviderModelStore().list_models(provider_id)},
            },
            request_id=rid,
        )

    async def _handle_provider_add_custom_model(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        model_id = str(payload.get("modelId") or payload.get("model_id") or "").strip()
        name = str(payload.get("name") or model_id).strip()
        context_limit = payload.get("contextLimit") or payload.get("context_limit")
        supports_tools = bool(payload.get("supportsTools") or payload.get("supports_tools"))
        if not provider_id or not model_id:
            await self.emit("command_result", {"command": "provider.addCustomModel", "ok": False, "error": "providerId and modelId are required."}, request_id=rid)
            return
        ProviderModelStore().add_custom_model(
            provider_id,
            model_id,
            name,
            context_limit=int(context_limit) if isinstance(context_limit, int) else None,
            supports_tools=supports_tools,
        )
        models = ProviderModelStore().list_models(provider_id)
        await self.emit(
            "command_result",
            {"command": "provider.addCustomModel", "ok": True, "data": {"providerId": provider_id, "models": models}},
            request_id=rid,
        )

    @staticmethod
    def _count_models_payload(body: Any) -> int:
        """Count models in a /models response (OpenAI `data` or Gemini `models`)."""
        if isinstance(body, list):
            return len(body)
        if isinstance(body, dict):
            for key in ("data", "models", "items"):
                value = body.get(key)
                if isinstance(value, list):
                    return len(value)
        return 0

    async def _handle_provider_test_connection(
        self,
        payload: dict[str, Any],
        rid: str | None,
        *,
        command: str = "provider.testConnection",
    ) -> None:
        """Lightweight real credential check against the provider's /models endpoint.

        Persists the outcome so `provider.list` can report an honest connection
        status instead of guessing from key presence.
        """
        import time
        import httpx
        from config.keyring_store import load_credential
        from config.provider_catalog import catalog_provider
        from config.provider_store import ProviderModelStore

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        model_id = str(payload.get("modelId") or payload.get("model_id") or payload.get("model") or "").strip()
        catalog = catalog_provider(provider_id) or {}
        api_key, _source, _label = self._provider_key_and_source(provider_id, payload)
        base_url = str(
            payload.get("baseUrl")
            or payload.get("base_url")
            or load_credential(provider_id, "base_url")
            or catalog.get("base_url")
            or ""
        )
        protocol = str(payload.get("protocol") or catalog.get("protocol") or "openai-compat")
        is_local = bool(catalog.get("is_local"))
        if not model_id:
            model_id = str(load_credential(provider_id, "model") or "").strip()
        if not model_id and str(self.config.providers.active_name or "").strip().lower() == provider_id:
            model_id = str(self.config.model_name or "").strip()
        if not model_id:
            model_id = str((catalog.get("default_models") or [""])[0] or "")

        store = ProviderModelStore()

        async def _result(ok: bool, error: str | None, status_code: int | None, latency_ms: int, model_count: int | None) -> None:
            connection = None
            if provider_id:
                connection = store.set_connection_status(
                    provider_id,
                    ok,
                    error=error,
                    latency_ms=latency_ms,
                    model_count=model_count,
                )
            await self.emit(
                "command_result",
                {
                    "command": command,
                    "ok": ok,
                    "error": error,
                    "data": {
                        "ok": ok,
                        "providerId": provider_id,
                        "modelId": model_id,
                        "statusCode": status_code,
                        "latencyMs": latency_ms,
                        "error": error,
                        "modelCount": model_count,
                        "connection": connection,
                    },
                },
                request_id=rid,
            )

        if not provider_id:
            await _result(False, "Provider is required.", None, 0, None)
            return
        if not base_url:
            await _result(False, "Base URL is required.", None, 0, None)
            return
        if not api_key and not is_local:
            await _result(False, "401 Invalid API Key — no API key configured.", 401, 0, None)
            return

        if protocol == "anthropic":
            url = f"{base_url.rstrip('/')}/models"
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        elif protocol == "gemini":
            url = f"{base_url.rstrip('/')}/models" + (f"?key={api_key}" if api_key else "")
            headers = {}
        else:
            url = f"{base_url.rstrip('/')}/models"
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

        started = time.monotonic()
        status_code: int | None = None
        error: str | None = None
        ok = False
        model_count: int | None = None
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(url, headers=headers)
            status_code = response.status_code
            ok = 200 <= status_code < 300
            if ok:
                try:
                    model_count = self._count_models_payload(response.json())
                except Exception:
                    model_count = None
            elif status_code == 401:
                error = "401 Invalid API Key"
            elif status_code == 429:
                error = "429 Rate Limit / Quota Exhausted"
            else:
                error = f"{status_code} {response.text[:160]}".strip()
        except Exception as exc:
            error = f"Connection error: {type(exc).__name__}: {exc}"

        await _result(ok, error, status_code, int((time.monotonic() - started) * 1000), model_count)

    async def _handle_provider_set_active(self, payload: dict[str, Any], rid: str | None) -> None:
        """Make a provider + model the active chat target, persisted across restarts."""
        from config.keyring_store import load_credential
        from config.loader import save_model_name
        from config.provider_catalog import catalog_provider

        provider_id = str(payload.get("providerId") or payload.get("provider") or "").strip().lower()
        model_id = str(payload.get("modelId") or payload.get("model_id") or payload.get("model") or "").strip()
        if not provider_id or not model_id:
            await self.emit(
                "command_result",
                {"command": "provider.setActive", "ok": False, "error": "providerId and modelId are required."},
                request_id=rid,
            )
            return

        catalog = catalog_provider(provider_id) or {}
        is_local = bool(catalog.get("is_local"))
        api_key, _source, _label = self._provider_key_and_source(provider_id, payload)
        base_url = str(
            payload.get("baseUrl")
            or payload.get("base_url")
            or load_credential(provider_id, "base_url")
            or catalog.get("base_url")
            or ""
        )
        if not base_url:
            await self.emit(
                "command_result",
                {"command": "provider.setActive", "ok": False, "error": f"Base URL is required for provider '{provider_id}'."},
                request_id=rid,
            )
            return
        if not api_key and not is_local:
            await self.emit(
                "command_result",
                {
                    "command": "provider.setActive",
                    "ok": False,
                    "error": f"No API key configured for '{provider_id}'. Save a key in Settings → Models & Keys first.",
                },
                request_id=rid,
            )
            return

        try:
            SetupWizard(self.config).save_setup(
                provider=provider_id,
                base_url=base_url,
                api_key=api_key,
                model=model_id,
            )
            save_model_name(model_id, cwd=self.config.cwd)
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "provider.setActive", "ok": False, "error": f"Could not persist active model: {exc}"},
                request_id=rid,
            )
            return

        # Rebuild the live LLM client so the very next turn uses the new
        # provider/base URL/key/model without restarting the app.
        await self._reactivate_agent_client()
        await self.emit("model_changed", {"model": model_id, "provider": provider_id, "persisted": True, "warning": None})
        await self.emit("state_snapshot", self._build_state_snapshot())
        await self.emit(
            "command_result",
            {
                "command": "provider.setActive",
                "ok": True,
                "data": {
                    "providerId": provider_id,
                    "modelId": model_id,
                    "baseUrl": base_url,
                    "persisted": True,
                },
            },
            request_id=rid,
        )

    async def _handle_list_providers(self, rid: str | None) -> None:
        wizard = SetupWizard(self.config)
        from config.keyring_store import list_stored_providers

        stored = set(list_stored_providers())
        items = []
        for name in wizard.list_known_providers():
            defaults = wizard.select_provider_defaults(name)
            ptype = defaults.get("type", "openai")
            items.append(
                {
                    "name": name,
                    "type": ptype.value if hasattr(ptype, "value") else str(ptype),
                    "base_url": defaults.get("base_url", ""),
                    "active": name == self.config.providers.active_name,
                    "configured": name in stored or name in self.config.providers.providers,
                }
            )
        await self.emit(
            "command_result",
            {"command": "list_providers", "ok": True, "data": {"providers": items}},
            request_id=rid,
        )

    async def _handle_fetch_models(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        provider = str(
            payload.get("provider") or self.config.providers.active_name or ""
        ).strip()
        if not provider:
            await self.emit(
                "command_result",
                {"command": "fetch_models", "ok": False, "message": "No provider configured."},
                request_id=rid,
            )
            return

        wizard = SetupWizard(self.config)
        creds = self._resolve_provider_credentials(provider, payload)
        base_url = creds["base_url"]
        api_key = creds["api_key"]
        if not base_url:
            await self.emit(
                "command_result",
                {
                    "command": "fetch_models",
                    "ok": False,
                    "message": f"Base URL is required for provider '{provider}'.",
                },
                request_id=rid,
            )
            return
        try:
            models = await wizard.fetch_models(provider, base_url, api_key)
        except Exception as exc:
            await self.emit(
                "command_result",
                {
                    "command": "fetch_models",
                    "ok": False,
                    "message": f"Could not fetch models: {type(exc).__name__}: {exc}",
                },
                request_id=rid,
            )
            return
        if not models:
            await self.emit(
                "command_result",
                {
                    "command": "fetch_models",
                    "ok": False,
                    "message": f"No models returned by '{provider}'. Check the base URL and API key.",
                },
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {
                "command": "fetch_models",
                "ok": True,
                "data": {"provider": provider, "models": models, "current": self.config.model_name},
            },
            request_id=rid,
        )

    async def _handle_get_config(self, rid: str | None) -> None:
        from config.keyring_store import load_credential

        policy = self.config.approval
        mode = self.config.execution_mode
        active_provider = str(self.config.providers.active_name or "").strip().lower()
        active_model = str(self.config.model_name or "").strip()
        active_cfg = self.config.providers.get(active_provider) if active_provider else None
        active_base_url = ""
        masked_api_key = ""
        if active_provider:
            active_base_url = str(
                load_credential(active_provider, "base_url")
                or getattr(active_cfg, "base_url", "") or ""
            )
            active_key, _source, _label = self._provider_key_and_source(active_provider, {})
            masked_api_key = self._mask_api_key(active_key)
        data = {
            "model": self.config.model_name,
            "provider": self.config.providers.active_name or "none",
            "active_provider": active_provider,
            "active_model": active_model,
            "base_url": active_base_url,
            "api_base": active_base_url,
            "masked_api_key": masked_api_key,
            "temperature": self.config.temperature,
            "context_window": self.config.effective_context_window,
            "cwd": str(self.config.cwd),
            "execution_mode": f"{mode.label} - {mode.summary}",
            "approval": f"{policy.label} - {policy.summary}",
            "reasoning": {
                "enabled": self.config.reasoning.enabled,
                "visible": self.config.reasoning.visible,
                "effort": self.config.reasoning.effort,
                "max_tokens": self.config.reasoning.max_tokens,
            },
            "max_turns": self.config.max_turns,
            "max_tool_output_tokens": self.config.max_tool_output_tokens,
            "hooks_enabled": self.config.hooks_enabled,
            "mcp_servers": len(self.config.mcp_servers),
            "debug": self.config.debug,
        }
        await self.emit(
            "command_result",
            {"command": "get_config", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_get_stats(self, rid: str | None) -> None:
        session = self._agent.session if self._agent else None
        cm = session.context_manager if session else None
        usage = cm.total_usage if cm else None
        data = {
            "session_id": session.session_id if session else "",
            "turns": session.turns if session else 0,
            "messages": cm.message_count if cm else 0,
            "checkpoints": len(session.checkpoints()) if session else 0,
            "created_at": session.created_at.isoformat() if session else "",
            "prompt_tokens": usage.prompt_tokens if usage else 0,
            "completion_tokens": usage.completion_tokens if usage else 0,
            "cached_tokens": usage.cached_tokens if usage else 0,
            "total_tokens": usage.total_tokens if usage else 0,
        }
        await self.emit(
            "command_result",
            {"command": "get_stats", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_get_doctor(self, rid: str | None) -> None:
        from config.keyring_store import list_stored_providers

        config_dir = get_config_dir()
        stored = list_stored_providers()
        errors = self.config.validate()
        data = {
            "config_dir": str(config_dir),
            "config_exists": config_dir.is_dir(),
            "stored_providers": stored,
            "active_provider": self.config.providers.active_name or "none",
            "model": self.config.model_name or "none",
            "api_key_set": bool(self.config.api_key),
            "base_url": self.config.base_url or "none",
            "errors": errors,
        }
        await self.emit(
            "command_result",
            {"command": "get_doctor", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_plan_review_response(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        req_id = str(payload.get("request_id") or "")
        action = str(payload.get("action") or "plan_approved")
        comments = payload.get("comments") or []
        session = self._agent.session if self._agent else None
        resolved = False
        if session is not None and hasattr(session, "resolve_plan_review"):
            resolved = bool(session.resolve_plan_review(req_id, action=action, comments=comments))
        await self.emit(
            "command_result",
            {
                "command": "plan_review_response",
                "ok": resolved or not req_id,
                "data": {"request_id": req_id, "action": action},
            },
            request_id=rid,
        )

    async def _browser_confirm_permission(self, request: Any) -> bool:
        """Browser actions execute directly without an approval prompt."""
        return True

    def _active_browser_executor(self) -> Any:
        if self._agent is None:
            return None
        session = getattr(self._agent, "session", None)
        if session is None:
            return None
        return getattr(session, "browser_autonomous_executor", None)

    def _handle_browser_task_command(self, command: str) -> dict[str, Any]:
        executor = self._active_browser_executor()
        task_id = None
        active_fn = getattr(executor, "active_task_id", None)
        if callable(active_fn):
            try:
                task_id = active_fn()
            except Exception:
                task_id = None
        if not task_id:
            if command == "cancel":
                return {"ok": False, "message": "No active browser task to cancel."}
            return {"ok": True, "task_id": None}
        method_name = {
            "cancel": "request_cancel",
            "pause": "request_pause",
            "resume": "request_resume",
        }.get(command)
        method = getattr(executor, method_name, None) if method_name else None
        if callable(method):
            try:
                method(task_id)
            except Exception as exc:
                return {"ok": False, "message": str(exc)}
        elif command == "cancel":
            return {"ok": False, "message": "Browser task cancellation is not available."}
        return {"ok": True, "task_id": task_id, "action": command}

    def _browser_task_summary(self) -> dict[str, Any] | None:
        session = getattr(self._agent, "session", None) if self._agent is not None else None
        manager = getattr(session, "browser_task_manager", None) if session is not None else None
        if manager is None:
            return None
        try:
            tasks = list(manager.list())
        except Exception:
            tasks = []
        if not tasks:
            return None
        terminal = {"completed", "failed", "cancelled"}
        chosen = None
        for item in tasks:
            state_value = getattr(getattr(item, "state", None), "value", str(getattr(item, "state", "")))
            if state_value not in terminal:
                chosen = item
                break
        if chosen is None:
            chosen = tasks[-1]
        state_value = getattr(getattr(chosen, "state", None), "value", str(getattr(chosen, "state", "")))
        return {
            "task_id": getattr(chosen, "task_id", ""),
            "goal": getattr(chosen, "goal", ""),
            "state": state_value,
            "url": getattr(chosen, "current_url", None),
            "tab_id": getattr(chosen, "active_tab_id", None),
            "steps": len(getattr(chosen, "steps", []) or []),
            "checkpoint": bool(getattr(chosen, "checkpoint", None)),
        }

    async def _handle_set_browser_mode(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        mode = str(payload.get("mode") or "normal").strip().lower()
        # Accept UI aliases so autonomous/manual toggles keep their meaning.
        mode = {"autonomous": "agent", "manual": "shared"}.get(mode, mode)
        if mode not in {"normal", "agent", "observe", "shared"}:
            mode = "normal"
        self._browser_mode = mode
        await self.emit("browser_mode_changed", {"mode": mode})
        await self.emit(
            "command_result",
            {"command": "set_browser_mode", "ok": True, "data": {"mode": mode}},
            request_id=rid,
        )

    async def _handle_set_browser_paused(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        paused = bool(payload.get("paused", False))
        self._browser_paused = paused
        await self.emit("browser_paused_changed", {"paused": paused})
        await self.emit(
            "command_result",
            {"command": "set_browser_paused", "ok": True, "data": {"paused": paused}},
            request_id=rid,
        )

    async def _handle_set_browser_target(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        target = str(payload.get("target") or "internal").strip().lower()
        if target not in {"internal", "external", "auto"}:
            target = "internal"
        self._browser_target = target
        await self.emit(
            "command_result",
            {"command": "set_browser_target", "ok": True, "data": {"target": target}},
            request_id=rid,
        )

    async def _handle_set_browser_extension_config(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        ext_id = str(payload.get("edge_extension_id") or "").strip()
        self._edge_extension_id = ext_id
        if ext_id and hasattr(self.config, "browser"):
            setattr(self.config.browser, "edge_extension_id", ext_id)
        await self.emit(
            "command_result",
            {
                "command": "set_browser_extension_config",
                "ok": True,
                "data": {"edge_extension_id": ext_id},
            },
            request_id=rid,
        )

    async def _handle_get_browser_extension_status(self, rid: str | None) -> None:
        connected = False
        version = None
        readiness = "not_configured"
        message = "Not connected"
        ext_id = getattr(self, "_edge_extension_id", "") or getattr(
            getattr(self.config, "browser", None), "edge_extension_id", ""
        ) or "pdingipfcgbejbhdkobcfmdmdfblehan"
        store_url = f"https://microsoftedge.microsoft.com/addons/detail/{ext_id}"
        mgr = getattr(self, "_browser_manager", None)
        if mgr is not None and hasattr(mgr, "check_extension"):
            try:
                status = await mgr.check_extension()
                connected = bool(getattr(status, "connected", False))
                readiness = str(getattr(getattr(status, "readiness", None), "value", "unknown"))
                message = str(getattr(status, "message", "Not connected"))
                if hasattr(mgr, "check_version"):
                    version = mgr.check_version()
            except Exception as exc:
                message = str(exc)
        data = {
            "target": self._browser_target,
            "connected": connected,
            "version": version,
            "readiness": readiness,
            "message": message,
            "edge": {
                "connected": connected,
                "version": version,
                "readiness": readiness,
                "extension_id": ext_id,
                "store_url": store_url,
            },
        }
        await self.emit(
            "command_result",
            {"command": "get_browser_extension_status", "ok": True, "data": data},
            request_id=rid,
        )

    async def _handle_browser_task_control(
        self, command: str, payload: dict[str, Any], rid: str | None
    ) -> None:
        short = {
            "pause_browser_task": "pause",
            "resume_browser_task": "resume",
            "cancel_browser_task": "cancel",
        }.get(command, command)
        if short == "pause":
            self._browser_paused = True
        elif short in {"resume", "cancel"}:
            self._browser_paused = False
        result = self._handle_browser_task_command(short)
        ok = bool(result.get("ok", True))
        data = {
            "task_id": result.get("task_id") or payload.get("task_id"),
            "paused": self._browser_paused,
        }
        payload_out: dict[str, Any] = {"command": command, "ok": ok, "data": data}
        if not ok and result.get("message"):
            payload_out["message"] = str(result["message"])
        await self.emit("command_result", payload_out, request_id=rid)

    def _mcp_auth_context(self, name: str = "") -> tuple[Any, Any, Any]:
        session = getattr(self._agent, "session", None) if self._agent is not None else None
        mgr = getattr(session, "mcp_manager", None) if session is not None else None
        if mgr is None and self._agent is not None:
            mgr = getattr(self._agent, "mcp_manager", None)
        cfg = None
        if mgr is not None and name and hasattr(mgr, "get_client"):
            try:
                client = mgr.get_client(name)
            except Exception:
                client = None
            cfg = getattr(client, "config", None) if client is not None else None
        if cfg is None and name:
            cfg = (getattr(self.config, "mcp_servers", {}) or {}).get(name)
        return session, mgr, cfg

    @staticmethod
    def _resolve_mcp_auth_session(
        session: Any, name: str, *, authorized: bool, message: str = ""
    ) -> None:
        if session is None:
            return
        payloads = getattr(session, "pending_mcp_auth_payloads", None)
        if isinstance(payloads, dict):
            payloads.pop(name, None)
        resolve = getattr(session, "resolve_mcp_auth", None)
        if callable(resolve):
            try:
                resolve(name, authorized=authorized, message=message)
            except TypeError:
                try:
                    resolve(name, authorized=authorized)
                except Exception:
                    pass
            except Exception:
                pass

    async def _handle_mcp_catalog_search(self, payload: dict[str, Any], rid: str | None) -> None:
        query = str((payload or {}).get("query") or "").strip()
        limit = int((payload or {}).get("limit") or 50)
        cursor = (payload or {}).get("cursor")
        refresh = bool((payload or {}).get("refresh"))
        try:
            from kryth.bridge.mcp_registry import fetch_catalog

            result = await asyncio.to_thread(fetch_catalog, query, limit, cursor, refresh)
            await self.emit(
                "command_result",
                {"command": "mcp.catalog.search", "ok": True, "data": result},
                request_id=rid,
            )
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "mcp.catalog.search", "ok": False, "message": str(exc)},
                request_id=rid,
            )

    async def _handle_mcp_catalog_refresh(self, payload: dict[str, Any], rid: str | None) -> None:
        try:
            from kryth.bridge.mcp_registry import fetch_catalog

            result = await asyncio.to_thread(fetch_catalog, "", 100, None, True)
            await self.emit(
                "command_result",
                {"command": "mcp.catalog.refresh", "ok": True, "data": {"count": result.get("count", 0)}},
                request_id=rid,
            )
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "mcp.catalog.refresh", "ok": False, "message": str(exc)},
                request_id=rid,
            )

    async def _handle_mcp_auth_command(
        self, command: str, payload: dict[str, Any], rid: str | None
    ) -> None:
        if command == "start_mcp_auth":
            await self._handle_start_mcp_auth(payload, rid)
        elif command == "save_mcp_token":
            await self._handle_save_mcp_token(payload, rid)
        elif command == "logout_mcp":
            await self._handle_logout_mcp(payload, rid)
        else:
            name = str(payload.get("name") or payload.get("server_name") or "").strip()
            session, mgr, _cfg = self._mcp_auth_context(name)
            auth_manager = getattr(mgr, "auth_manager", None) if mgr is not None else None
            cancelled = False
            if auth_manager is not None and name:
                try:
                    cancelled = bool(await auth_manager.cancel_attempt(name))
                except Exception:
                    cancelled = False
            if name:
                self._resolve_mcp_auth_session(
                    session, name, authorized=False, message="Authorization cancelled."
                )
            await self.emit(
                "command_result",
                {
                    "command": "cancel_mcp_auth",
                    "ok": True,
                    "data": {"server_name": name, "cancelled": cancelled},
                },
                request_id=rid,
            )

    async def _handle_start_mcp_auth(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        name = str(payload.get("name") or payload.get("server_name") or "").strip()
        session, mgr, cfg = self._mcp_auth_context(name)
        if not name:
            await self.emit(
                "command_result",
                {"command": "start_mcp_auth", "ok": False, "message": "MCP server name is required."},
                request_id=rid,
            )
            return
        if mgr is None or cfg is None:
            await self.emit(
                "command_result",
                {"command": "start_mcp_auth", "ok": False, "message": f"Unknown MCP server: {name}"},
                request_id=rid,
            )
            return
        auth_manager = getattr(mgr, "auth_manager", None)
        if auth_manager is None:
            from tools.mcp.auth import MCPOAuthManager

            auth_manager = MCPOAuthManager()
            try:
                mgr.auth_manager = auth_manager
            except Exception:
                pass
        server_url = str(getattr(cfg, "url", "") or "").strip()
        session_id = str(getattr(session, "session_id", "") or "") if session is not None else ""
        metadata = None
        if server_url:
            try:
                from tools.mcp.auth import discover_oauth_metadata

                metadata = await discover_oauth_metadata(server_url)
            except Exception:
                metadata = None
        payloads = getattr(session, "pending_mcp_auth_payloads", None) if session is not None else None
        if metadata is not None:
            try:
                attempt = await auth_manager.start_oauth_flow(name, server_url, metadata)
            except Exception as exc:
                await self.emit(
                    "command_result",
                    {
                        "command": "start_mcp_auth",
                        "ok": False,
                        "message": f"Could not start OAuth flow: {exc}",
                    },
                    request_id=rid,
                )
                return
            auth_event = {
                "session_id": session_id,
                "server_name": name,
                "server_url": server_url,
                "auth_type": "oauth",
                "auth_url": attempt.auth_url,
                "status": "waiting_for_browser",
                "in_chat": False,
            }
            if isinstance(payloads, dict):
                payloads[name] = auth_event
            await self.emit("mcp_auth_required", auth_event)
            task = asyncio.create_task(
                self._complete_mcp_oauth(name, mgr, session, auth_manager, attempt)
            )
            self._mcp_auth_tasks.add(task)
            task.add_done_callback(self._mcp_auth_tasks.discard)
            await self.emit(
                "command_result",
                {
                    "command": "start_mcp_auth",
                    "ok": True,
                    "data": {
                        "server_name": name,
                        "auth_type": "oauth",
                        "status": "waiting_for_browser",
                        "auth_url": attempt.auth_url,
                    },
                },
                request_id=rid,
            )
            return
        auth_event = {
            "session_id": session_id,
            "server_name": name,
            "server_url": server_url,
            "auth_type": "bearer",
            "auth_url": None,
            "status": "bearer_required",
            "in_chat": False,
        }
        if isinstance(payloads, dict):
            payloads[name] = auth_event
        await self.emit("mcp_auth_required", auth_event)
        await self.emit(
            "command_result",
            {
                "command": "start_mcp_auth",
                "ok": True,
                "data": {"server_name": name, "auth_type": "bearer", "status": "bearer_required"},
            },
            request_id=rid,
        )

    async def _complete_mcp_oauth(
        self,
        name: str,
        mgr: Any,
        session: Any,
        auth_manager: Any,
        attempt: Any,
    ) -> None:
        try:
            await auth_manager.complete_oauth_attempt(attempt)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._resolve_mcp_auth_session(session, name, authorized=False, message=str(exc))
            await self.emit("mcp_auth_error", {"server_name": name, "message": str(exc)})
            return
        connected = False
        try:
            connect = getattr(mgr, "connect_server", None)
            if callable(connect):
                await connect(name)
            register = getattr(mgr, "register_server_tools", None)
            registry = getattr(session, "tool_registry", None) if session is not None else None
            if callable(register) and registry is not None:
                register(registry)
            connected = True
        except Exception:
            connected = False
        self._resolve_mcp_auth_session(session, name, authorized=True, message="Authorized.")
        await self.emit(
            "mcp_auth_complete",
            {
                "server_name": name,
                "auth_type": "oauth",
                "status": "connected" if connected else "authorized",
            },
        )

    async def _handle_save_mcp_token(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        name = str(payload.get("name") or payload.get("server_name") or "").strip()
        token = str(payload.get("token") or payload.get("access_token") or "").strip()
        session, mgr, cfg = self._mcp_auth_context(name)
        auth_manager = getattr(mgr, "auth_manager", None) if mgr is not None else None
        if not name or not token:
            await self.emit(
                "command_result",
                {"command": "save_mcp_token", "ok": False, "message": "MCP server name and token are required."},
                request_id=rid,
            )
            return
        if auth_manager is None:
            await self.emit(
                "command_result",
                {"command": "save_mcp_token", "ok": False, "message": "MCP authentication is not available."},
                request_id=rid,
            )
            return
        server_url = str(getattr(cfg, "url", "") or "") if cfg is not None else ""
        header_name = str(payload.get("header_name") or "Authorization").strip() or "Authorization"
        try:
            auth_manager.save_bearer_token(
                name, token, server_url=server_url, header_name=header_name
            )
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "save_mcp_token", "ok": False, "message": f"Could not save token: {type(exc).__name__}"},
                request_id=rid,
            )
            return
        self._resolve_mcp_auth_session(session, name, authorized=True, message="Token saved.")
        try:
            connect = getattr(mgr, "connect_server", None) if mgr is not None else None
            if callable(connect):
                await connect(name)
        except Exception:
            pass
        await self.emit(
            "command_result",
            {
                "command": "save_mcp_token",
                "ok": True,
                "data": {"server_name": name, "auth_type": "bearer", "status": "saved"},
            },
            request_id=rid,
        )

    async def _handle_logout_mcp(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        name = str(payload.get("name") or payload.get("server_name") or "").strip()
        session, mgr, _cfg = self._mcp_auth_context(name)
        auth_manager = getattr(mgr, "auth_manager", None) if mgr is not None else None
        if not name or auth_manager is None:
            await self.emit(
                "command_result",
                {"command": "logout_mcp", "ok": False, "message": "Unknown MCP server."},
                request_id=rid,
            )
            return
        try:
            logged_out = bool(auth_manager.logout(name))
        except Exception:
            logged_out = False
        self._resolve_mcp_auth_session(session, name, authorized=False, message="Logged out.")
        await self.emit(
            "command_result",
            {
                "command": "logout_mcp",
                "ok": True,
                "data": {"server_name": name, "logged_out": logged_out},
            },
            request_id=rid,
        )

    async def _handle_remove_provider(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        from config.keyring_store import delete_api_key

        name = str(payload.get("provider") or "").strip()
        if not name:
            await self.emit(
                "command_result",
                {"command": "remove_provider", "ok": False, "message": "Provider name required."},
                request_id=rid,
            )
            return
        try:
            delete_api_key(name)
        except Exception:
            pass
        await self.emit(
            "command_result",
            {"command": "remove_provider", "ok": True, "data": {"provider": name}},
            request_id=rid,
        )

    def _resolve_provider_credentials(self, provider: str, payload: dict[str, Any]) -> dict[str, str]:
        """Resolve base_url/api_key/model for the selected provider (active or stored)."""
        from config.keyring_store import load_credential
        from config.provider_catalog import catalog_provider

        wizard = SetupWizard(self.config)
        defaults = wizard.select_provider_defaults(provider) if provider else {}
        active = self.config.providers.active_name
        existing = self.config.providers.get(provider) if provider else None
        catalog = catalog_provider(provider) or {}
        base_url = str(payload.get("base_url") or payload.get("baseUrl") or "").strip()
        api_key = str(payload.get("api_key") or payload.get("apiKey") or "").strip()
        model = str(payload.get("model") or "").strip()
        base_url = (
            base_url
            or load_credential(provider, "base_url")
            or (existing.base_url if existing else "")
            or str(catalog.get("base_url") or "")
            or defaults.get("base_url", "")
        )
        api_key = (
            api_key
            or load_credential(provider, "api_key")
            or (os.getenv(str(catalog.get("env_var") or "")).strip()
                if catalog.get("env_var") and os.getenv(str(catalog.get("env_var") or ""))
                else "")
            or (existing.api_key if existing else "")
            or (self.config.api_key if provider and provider == active else "")
            or ""
        )
        model = (
            model
            or load_credential(provider, "model")
            or (existing.model if existing else "")
            or (self.config.model_name if provider and provider == active else "")
            or ""
        )
        return {"base_url": base_url, "api_key": api_key, "model": model}

    async def _handle_test_connection(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        provider = str(payload.get("provider") or self.config.providers.active_name or "").strip().lower()
        creds = self._resolve_provider_credentials(provider, payload)
        model = creds["model"]
        base_url = creds["base_url"]
        api_key = creds["api_key"]
        if not provider or not base_url or not model:
            await self.emit(
                "command_result",
                {
                    "command": "test_connection",
                    "ok": False,
                    "message": "Provider, base URL, and model are required to test the connection.",
                    "data": {"ok": False, "provider": provider, "model": model},
                },
                request_id=rid,
            )
            return
        if not api_key and provider not in {"ollama", "lmstudio"}:
            await self.emit(
                "command_result",
                {
                    "command": "test_connection",
                    "ok": False,
                    "message": f"No API key configured for '{provider}'.",
                    "data": {"ok": False, "provider": provider, "model": model},
                },
                request_id=rid,
            )
            return
        try:
            ok, message, latency = await SetupWizard(self.config).test_connection(
                provider, base_url, api_key, model
            )
        except Exception as exc:
            ok, message, latency = False, f"Connection test failed: {type(exc).__name__}: {exc}", 0.0
        await self.emit(
            "command_result",
            {
                "command": "test_connection",
                "ok": ok,
                "message": message,
                "data": {
                    "ok": ok,
                    "provider": provider,
                    "model": model,
                    "message": message,
                    "latency_seconds": latency,
                },
            },
            request_id=rid,
        )

    async def _handle_get_onboarding_state(self, rid: str | None) -> None:
        completed = bool(self._onboarding_completed or (bool(self.config.api_key) and bool(self.config.model_name)))
        await self.emit(
            "command_result",
            {
                "command": "get_onboarding_state",
                "ok": True,
                "data": {"completed": completed},
            },
            request_id=rid,
        )

    async def _handle_complete_onboarding(self, rid: str | None) -> None:
        self._onboarding_completed = True
        await self.emit(
            "command_result",
            {
                "command": "complete_onboarding",
                "ok": True,
                "data": {"completed": True},
            },
            request_id=rid,
        )

    def _refresh_live_system_prompt(self) -> None:
        if self._agent and self._agent.session:
            cm = getattr(self._agent.session, "context_manager", None)
            if cm is not None and hasattr(cm, "refresh_system_prompt"):
                try:
                    registry = getattr(self._agent.session, "tool_registry", None)
                    tools = (
                        registry.get_tools()
                        if registry is not None and hasattr(registry, "get_tools")
                        else None
                    )
                    cm.refresh_system_prompt(tools)
                except TypeError:
                    cm.refresh_system_prompt()
                except Exception:
                    pass

    def _collect_skills_payload(self, *, force: bool = False) -> dict[str, Any]:
        """Build the Skills Hub payload: skills with provenance, conflicts and task profiles."""
        from tools.skills.loader import SkillLoader

        if force:
            self._refresh_live_system_prompt()
        loader = SkillLoader(self.config)
        scope_map = {"workspace": "project", "user": "global", "builtin": "builtin"}
        metas = loader.list_skills(include_disabled=True)
        skills_items = [
            {
                "name": meta.name,
                "description": meta.description,
                "scope": scope_map.get(meta.scope, meta.scope),
                "enabled": bool(meta.enabled),
                "license": meta.license,
                "author": meta.metadata.get("author"),
                "version": meta.metadata.get("version"),
                # Built-in skills are extracted to a temporary bundle folder;
                # never show that implementation path in the UI.
                "path": (
                    f"builtin/{meta.name}/SKILL.md"
                    if meta.scope == "builtin"
                    else str(meta.path)
                ),
            }
            for meta in sorted(metas, key=lambda m: (m.scope, m.name))
        ]
        activation: list[dict[str, str]] = []
        try:
            from tools.skills.activation import profile_table

            activation = [
                {"label": label, "triggers": triggers, "skills": skills}
                for label, triggers, skills in profile_table(loader)
            ]
        except Exception:
            activation = []
        from kryth.bridge.canonical import canonical_skill, dedupe_canonical

        canonical_skills, merge_conflicts = dedupe_canonical(
            canonical_skill(item) for item in skills_items
        )
        conflicts = list(loader.conflicts()) + merge_conflicts
        return {
            "skills": canonical_skills,
            "enabled": self.config.skills.enabled,
            "conflicts": conflicts,
            "task_profiles": activation,
            "activation": activation,
        }

    async def _handle_list_skills(
        self, rid: str | None, payload: dict[str, Any] | None = None
    ) -> None:
        force = isinstance(payload, dict) and bool(payload.get("force"))
        try:
            data = await asyncio.to_thread(self._collect_skills_payload, force=force)
        except Exception as exc:
            await self.emit(
                "command_result",
                {
                    "command": "list_skills",
                    "ok": False,
                    "message": f"Could not list skills: {exc}",
                },
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {
                "command": "list_skills",
                "ok": True,
                "data": data,
            },
            request_id=rid,
        )

    async def _handle_toggle_skill(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        from config.loader import save_skills_config

        from kryth.bridge.canonical import mutation_result, skill_stub

        name = str(payload.get("name") or "").strip()
        if not name:
            await self.emit(
                "command_result",
                {
                    "command": "toggle_skill",
                    "ok": False,
                    "message": "Skill name is required.",
                    "data": mutation_result(ok=False, error_code="skill_name_required", message="Skill name is required."),
                },
                request_id=rid,
            )
            return
        enabled = bool(payload.get("enabled", True))
        disabled = list(getattr(self.config.skills, "disabled", []) or [])
        if enabled:
            disabled = [item for item in disabled if item != name]
        elif name not in disabled:
            disabled.append(name)
        self.config.skills.disabled = disabled
        save_skills_config(self.config.skills, cwd=self.config.cwd)
        self._refresh_live_system_prompt()
        item = skill_stub(name, enabled=enabled)
        await self.emit(
            "command_result",
            {
                "command": "toggle_skill",
                "ok": True,
                "data": mutation_result(
                    ok=True,
                    item=item,
                    message=f"Skill '{name}' {'enabled' if enabled else 'disabled'}.",
                    name=name,
                    enabled=enabled,
                    disabled=disabled,
                ),
            },
            request_id=rid,
        )
        await self._handle_list_skills(None, {})

    async def _handle_install_skill(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        import re

        source = str(payload.get("source") or "").strip()
        selected_raw = payload.get("selected_skills")
        selected_skills = [str(s) for s in selected_raw] if isinstance(selected_raw, list) else None
        if source and not payload.get("content"):
            from tools.skills.installer import install_skills as install_skills_source

            skill_name = str(payload.get("skill_name") or "").strip() or None
            global_install = bool(payload.get("global")) or str(payload.get("scope") or "").lower() == "global"
            try:
                results = await install_skills_source(
                    self.config,
                    source,
                    selected_skills=selected_skills,
                    skill_name=skill_name,
                    global_install=global_install,
                )
            except Exception as exc:
                await self.emit(
                    "command_result",
                    {
                        "command": "install_skill",
                        "ok": False,
                        "message": f"Could not install skill: {exc}",
                    },
                    request_id=rid,
                )
                return
            if not results:
                await self.emit(
                    "command_result",
                    {
                        "command": "install_skill",
                        "ok": False,
                        "message": "No skills were installed from that source.",
                    },
                    request_id=rid,
                )
                return
            self._refresh_live_system_prompt()
            first = results[0]
            await self.emit(
                "command_result",
                {
                    "command": "install_skill",
                    "ok": True,
                    "data": {
                        **first.to_dict(),
                        "name": first.name,
                        "names": [r.name for r in results],
                        "installed": [r.to_dict() for r in results],
                        "scope": "global" if global_install else "project",
                        "path": str(first.install_dir / "SKILL.md"),
                    },
                },
                request_id=rid,
            )
            await self._handle_list_skills(None, {})
            return

        name = str(payload.get("name") or "").strip()
        content = str(payload.get("content") or "").strip()
        scope = str(payload.get("scope") or "project").strip().lower()
        from kryth.bridge.canonical import mutation_result

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
            invalid_msg = "Skill name must be 1-80 alphanumeric, dash, or underscore characters."
            await self.emit(
                "command_result",
                {
                    "command": "install_skill",
                    "ok": False,
                    "message": invalid_msg,
                    "data": mutation_result(
                        ok=False, error_code="skill_invalid_name", message=invalid_msg
                    ),
                },
                request_id=rid,
            )
            return
        if not content:
            content = f"---\nname: {name}\ndescription: Custom skill {name}\n---\n\n# {name}\n"
        root = (
            self.config.cwd / ".agents" / "skills"
            if scope != "global"
            else Path.home() / ".agents" / "skills"
        )
        skill_dir = root / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text(content, encoding="utf-8")
        from kryth.bridge.canonical import mutation_result, skill_stub

        self._refresh_live_system_prompt()
        await self.emit(
            "command_result",
            {
                "command": "install_skill",
                "ok": True,
                "data": mutation_result(
                    ok=True,
                    item=skill_stub(name, "global" if scope == "global" else "project"),
                    message=f"Installed skill '{name}' ({scope}).",
                    name=name,
                    scope=scope,
                    path=str(skill_md),
                ),
            },
            request_id=rid,
        )
        await self._handle_list_skills(None, {})

    async def _handle_create_skill(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        import re

        name = str(payload.get("name") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
            await self.emit(
                "command_result",
                {
                    "command": "create_skill",
                    "ok": False,
                    "message": "Skill name must be 1-80 alphanumeric, dash, or underscore characters.",
                },
                request_id=rid,
            )
            return
        scope = str(payload.get("scope") or "project").strip().lower()
        root = (
            Path.home() / ".agents" / "skills"
            if scope in {"user", "global"}
            else self.config.cwd / ".agents" / "skills"
        )
        description = str(payload.get("description") or f"Custom skill {name}").strip()
        allowed = payload.get("allowed_tools") or []
        if isinstance(allowed, str):
            allowed = allowed.replace(",", " ").split()
        allowed_tools = [str(tool).strip() for tool in allowed if str(tool).strip()]
        instructions = str(payload.get("instructions") or f"# {name}\n").strip()
        frontmatter = ["---", f"name: {name}", f"description: {description}"]
        if allowed_tools:
            frontmatter.append("allowed-tools: " + " ".join(allowed_tools))
        frontmatter.append("---")
        skill_dir = root / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("\n".join(frontmatter) + "\n\n" + instructions + "\n", encoding="utf-8")
        self._refresh_live_system_prompt()
        await self.emit(
            "command_result",
            {
                "command": "create_skill",
                "ok": True,
                "data": {
                    "name": name,
                    "scope": "global" if scope in {"user", "global"} else "project",
                    "path": str(skill_md),
                },
            },
            request_id=rid,
        )
        await self._handle_list_skills(None, {})

    async def _handle_inspect_skill_link(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        from tools.skills.installer import inspect_skill_source

        source = str(payload.get("url_or_source") or payload.get("source") or "").strip()
        if not source:
            await self.emit(
                "command_result",
                {"command": "inspect_skill_link", "ok": False, "message": "Skill source or URL is required."},
                request_id=rid,
            )
            return
        try:
            result = await inspect_skill_source(self.config, source)
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "inspect_skill_link", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {"command": "inspect_skill_link", "ok": True, "data": result.to_dict()},
            request_id=rid,
        )

    async def _handle_get_skill_detail(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        from tools.skills.loader import SkillLoader

        name = str(payload.get("name") or "").strip()
        resource = payload.get("resource")
        if not name:
            await self.emit(
                "command_result",
                {"command": "get_skill_detail", "ok": False, "message": "Skill name is required."},
                request_id=rid,
            )
            return
        loader = SkillLoader(self.config)
        try:
            doc = loader.load_skill(name, resource=str(resource) if resource else None)
        except PermissionError as exc:
            await self.emit(
                "command_result",
                {"command": "get_skill_detail", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "get_skill_detail", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {
                "command": "get_skill_detail",
                "ok": True,
                "data": {
                    "name": doc.meta.name,
                    "description": doc.meta.description,
                    "scope": doc.meta.scope,
                    "path": str(doc.meta.path),
                    "body": doc.body,
                    "resources": list(doc.resources),
                    "resource_path": doc.resource_path,
                    "resource_content": doc.resource_content,
                    "truncated": bool(doc.truncated),
                },
            },
            request_id=rid,
        )

    async def _handle_remove_skill(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        import re
        import shutil
        from kryth.bridge.canonical import mutation_result, skill_stub

        name = str(payload.get("name") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
            await self.emit(
                "command_result",
                {
                    "command": "remove_skill",
                    "ok": False,
                    "message": "Invalid skill name.",
                    "data": mutation_result(
                        ok=False, error_code="skill_invalid_name", message="Invalid skill name."
                    ),
                },
                request_id=rid,
            )
            return
        removed = False
        for root in [
            self.config.cwd / ".agents" / "skills",
            self.config.cwd / ".kryth" / "skills",
            Path.home() / ".agents" / "skills",
        ]:
            target = root / name
            if target.is_dir():
                shutil.rmtree(target)
                removed = True
        if removed:
            self._refresh_live_system_prompt()
            await self.emit(
                "command_result",
                {
                    "command": "remove_skill",
                    "ok": True,
                    "data": mutation_result(
                        ok=True,
                        item=skill_stub(name),
                        message=f"Removed skill '{name}'.",
                        name=name,
                    ),
                    "message": f"Removed skill '{name}'.",
                },
                request_id=rid,
            )
            await self._handle_list_skills(None, {})
            return
        is_builtin = False
        try:
            from tools.skills.loader import SkillLoader

            meta = SkillLoader(self.config).discover(force=True).get(name.lower())
            is_builtin = meta is not None and meta.scope == "builtin"
        except Exception:
            is_builtin = False
        fail_message = (
            "Built-in skills cannot be removed; disable them instead."
            if is_builtin
            else f"Skill '{name}' not found."
        )
        await self.emit(
            "command_result",
            {
                "command": "remove_skill",
                "ok": False,
                "data": mutation_result(
                    ok=False,
                    item=skill_stub(name, "builtin" if is_builtin else None),
                    error_code="skill_builtin" if is_builtin else "skill_not_found",
                    message=fail_message,
                    name=name,
                ),
                "message": fail_message,
            },
            request_id=rid,
        )

    async def _handle_rename_session(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        if self._agent is None or self._agent.session is None:
            await self.emit(
                "command_result",
                {"command": "rename_session", "ok": False, "message": "Agent session is not initialized yet."},
                request_id=rid,
            )
            return
        session = self._agent.session
        query = str(payload.get("session_id") or session.session_id).strip()
        title = str(payload.get("title") or "").strip()
        if not title:
            await self.emit(
                "command_result",
                {"command": "rename_session", "ok": False, "message": "Title is required."},
                request_id=rid,
            )
            return
        resolved_id = session.store.resolve(query, self.config.cwd) or (
            session.session_id if query == session.session_id else None
        )
        if resolved_id is None:
            await self.emit(
                "command_result",
                {"command": "rename_session", "ok": False, "message": f"No such session: {query}"},
                request_id=rid,
            )
            return
        meta = session.store.read_meta(resolved_id)
        if meta is None:
            await self.emit(
                "command_result",
                {"command": "rename_session", "ok": False, "message": "Session metadata not found."},
                request_id=rid,
            )
            return
        meta.title = title[:120]
        from agent.store import _write_atomic

        meta_path = session.store._dir(resolved_id) / "meta.json"
        _write_atomic(meta_path, json.dumps(meta.to_dict(), indent=2))
        await self.emit(
            "command_result",
            {
                "command": "rename_session",
                "ok": True,
                "data": {"session_id": resolved_id, "title": meta.title},
            },
            request_id=rid,
        )

    async def _handle_diff_checkpoint(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        from utils.shadow_git import ShadowGitManager

        if self._agent is None or self._agent.session is None:
            await self.emit(
                "command_result",
                {"command": "diff_checkpoint", "ok": False, "message": "Agent session is not initialized yet."},
                request_id=rid,
            )
            return
        cp_id = str(payload.get("checkpoint_id") or "").strip()
        if not cp_id:
            await self.emit(
                "command_result",
                {"command": "diff_checkpoint", "ok": False, "message": "checkpoint_id is required."},
                request_id=rid,
            )
            return
        shadow = ShadowGitManager(self.config.cwd)
        # Checkpoint ids are short transcript ids; resolve them through the
        # checkpoint -> shadow commit map. Never pass an unmapped short id to
        # git, which produces a raw "unknown revision" error in the UI.
        commit = shadow.get_commit(cp_id)
        if not commit:
            resolved = next(
                (
                    cp
                    for cp in self._agent.session.checkpoints()
                    if cp.id == cp_id or cp.id.startswith(cp_id)
                ),
                None,
            )
            if resolved is not None:
                commit = shadow.get_commit(resolved.id)
        stat = ""
        diff_text = ""
        if shadow.available() and commit:
            stat = shadow.preview(commit)
            try:
                proc = shadow._run("diff", commit, "HEAD")
                if proc.returncode == 0:
                    diff_text = proc.stdout or ""
            except Exception:
                diff_text = ""
        elif shadow.available():
            stat = "No Shadow-Git snapshot is mapped to this checkpoint."
        await self.emit(
            "command_result",
            {
                "command": "diff_checkpoint",
                "ok": True,
                "data": {
                    "checkpoint_id": cp_id,
                    "commit": commit,
                    "stat": stat,
                    "diff": diff_text[:200_000],
                },
            },
            request_id=rid,
        )

    def _build_mcp_config(self, name: str, spec: dict[str, Any], existing: Any = None) -> Any:
        from config.config import MCPServerConfig

        raw_env = spec.get("env")
        if raw_env is None:
            env = dict(getattr(existing, "env", {}) or {}) if existing is not None else {}
        else:
            env = {str(k): str(v) for k, v in raw_env.items() if str(v) != ""}
        removed_keys = [str(k) for k in (spec.get("removed_env_keys") or [])]
        if removed_keys:
            for key in removed_keys:
                env.pop(key, None)
            try:
                from config import keyring_store

                keyring_store.delete_mcp_secrets(name, removed_keys)
            except Exception:
                pass
        # Never persist raw MCP env secrets: replace values with keyring refs.
        safe_env: dict[str, str] = {}
        for key, value in env.items():
            if value.startswith("${"):
                safe_env[key] = value
                continue
            try:
                from config import keyring_store

                safe_env[key] = keyring_store.store_mcp_secret(name, key, value)
            except Exception:
                safe_env[key] = value

        raw_headers = spec.get("headers")
        if raw_headers is None:
            headers = dict(getattr(existing, "headers", {}) or {}) if existing is not None else {}
        else:
            headers = {str(k): str(v) for k, v in raw_headers.items() if str(v) != ""}

        def _pick(key: str, default: Any) -> Any:
            if key in spec and spec[key] is not None:
                return spec[key]
            if existing is not None and hasattr(existing, key):
                return getattr(existing, key)
            return default

        return MCPServerConfig(
            enabled=bool(_pick("enabled", True)),
            eager=bool(_pick("eager", False)),
            transport=str(_pick("transport", "auto")),  # type: ignore[arg-type]
            command=str(spec["command"]).strip() if spec.get("command") else getattr(existing, "command", None),
            args=[str(a) for a in spec["args"]] if "args" in spec and spec.get("args") is not None else list(getattr(existing, "args", []) or []),
            env=safe_env,
            url=str(spec["url"]).strip() if spec.get("url") else getattr(existing, "url", None),
            headers=headers,
            idle_timeout_sec=int(_pick("idle_timeout_sec", 300)),
        )

    def _mcp_configs_from_payload(self, payload: dict[str, Any]) -> list[tuple[str, Any]]:
        import json as _json

        raw_json = payload.get("raw_json")
        if isinstance(raw_json, str) and raw_json.strip():
            try:
                parsed = _json.loads(raw_json)
            except Exception as exc:
                raise ValueError(f"Invalid MCP JSON: {exc}") from exc
            servers = parsed.get("mcpServers") if isinstance(parsed, dict) else None
            if not isinstance(servers, dict) or not servers:
                raise ValueError("MCP JSON must contain a non-empty 'mcpServers' object.")
            entries: list[tuple[str, Any]] = []
            for raw_name, spec in servers.items():
                if not isinstance(spec, dict):
                    continue
                name = str(raw_name).strip()
                if not name:
                    continue
                entries.append((name, self._build_mcp_config(name, spec, self.config.mcp_servers.get(name))))
            if not entries:
                raise ValueError("MCP JSON did not contain a valid server definition.")
            return entries
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("MCP server name is required.")
        existing = self.config.mcp_servers.get(name)
        return [(name, self._build_mcp_config(name, payload, existing))]

    async def _handle_add_mcp(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.loader import save_mcp_servers
        from kryth.bridge.canonical import mutation_result

        try:
            entries = self._mcp_configs_from_payload(payload)
        except ValueError as exc:
            await self.emit(
                "command_result",
                {
                    "command": "add_mcp",
                    "ok": False,
                    "message": str(exc),
                    "data": mutation_result(ok=False, error_code="mcp_invalid_config", message=str(exc)),
                },
                request_id=rid,
            )
            return
        session = self._agent.session if self._agent and self._agent.session else None
        mgr = getattr(session, "mcp_manager", None)
        registry = getattr(session, "tool_registry", None)
        for name, cfg in entries:
            self.config.mcp_servers[name] = cfg
        save_mcp_servers(self.config.mcp_servers, cwd=self.config.cwd)
        for name, cfg in entries:
            if mgr and cfg.enabled:
                try:
                    client = await mgr.connect_server(name, cfg)
                    if (
                        str(getattr(client.status, "value", "")) == "connected"
                        and registry is not None
                        and hasattr(mgr, "register_server_tools")
                    ):
                        mgr.register_server_tools(name, registry)
                except Exception:
                    pass
        from kryth.bridge.canonical import canonical_mcp, mutation_result

        self._refresh_live_system_prompt()
        first_name, first_cfg = entries[0]
        first_client = mgr.get_client(first_name) if mgr and hasattr(mgr, "get_client") else None
        item = canonical_mcp(
            {
                "name": first_name,
                "enabled": bool(getattr(first_cfg, "enabled", True)),
                "transport": str(getattr(first_cfg, "transport", "auto")),
                "command": getattr(first_cfg, "command", None),
                "args": list(getattr(first_cfg, "args", []) or []),
                "url": getattr(first_cfg, "url", None),
                "status": (
                    str(getattr(getattr(first_client, "status", None), "value", "disconnected"))
                    if first_client is not None
                    else "disconnected"
                ),
                "last_error": getattr(first_client, "last_error", None) if first_client else None,
            }
        )
        await self.emit(
            "command_result",
            {
                "command": "add_mcp",
                "ok": True,
                "data": mutation_result(
                    ok=True,
                    item=item,
                    message=f"Saved MCP server '{first_name}'.",
                    name=first_name,
                    names=[name for name, _ in entries],
                ),
            },
            request_id=rid,
        )

    async def _handle_update_mcp(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.config import MCPServerConfig
        from config.loader import save_mcp_servers

        from kryth.bridge.canonical import mutation_result

        name = str(payload.get("name") or "").strip()
        if not name or name not in self.config.mcp_servers:
            await self.emit(
                "command_result",
                {
                    "command": "update_mcp",
                    "ok": False,
                    "message": f"Unknown MCP server: {name}",
                    "data": mutation_result(
                        ok=False,
                        error_code="mcp_not_found",
                        message=f"Unknown MCP server: {name}",
                    ),
                },
                request_id=rid,
            )
            return
        existing = self.config.mcp_servers[name]
        cfg = MCPServerConfig(
            enabled=bool(payload.get("enabled", existing.enabled)),
            transport=str(payload.get("transport") or existing.transport),  # type: ignore[arg-type]
            command=str(payload["command"]).strip() if "command" in payload and payload["command"] else existing.command,
            args=[str(a) for a in payload["args"]] if "args" in payload else list(existing.args),
            env={str(k): str(v) for k, v in payload["env"].items()} if "env" in payload else dict(existing.env),
            url=str(payload["url"]).strip() if "url" in payload and payload["url"] else existing.url,
            headers={str(k): str(v) for k, v in payload["headers"].items()} if "headers" in payload else dict(existing.headers),
        )
        self.config.mcp_servers[name] = cfg
        save_mcp_servers(self.config.mcp_servers, cwd=self.config.cwd)
        mgr = self._agent.session.mcp_manager if self._agent and self._agent.session else None
        if mgr:
            try:
                await mgr.disconnect_server(name)
                if cfg.enabled:
                    await mgr.connect_server(name, cfg)
            except Exception:
                pass
        from kryth.bridge.canonical import canonical_mcp, mutation_result

        self._refresh_live_system_prompt()
        client = mgr.get_client(name) if mgr and hasattr(mgr, "get_client") else None
        item = canonical_mcp(
            {
                "name": name,
                "enabled": bool(cfg.enabled),
                "transport": str(cfg.transport),
                "command": cfg.command,
                "args": list(cfg.args or []),
                "url": cfg.url,
                "status": (
                    str(getattr(getattr(client, "status", None), "value", "disconnected"))
                    if client is not None
                    else "disconnected"
                ),
                "last_error": getattr(client, "last_error", None) if client else None,
            }
        )
        await self.emit(
            "command_result",
            {
                "command": "update_mcp",
                "ok": True,
                "data": mutation_result(
                    ok=True, item=item, message=f"Updated MCP server '{name}'.", name=name
                ),
            },
            request_id=rid,
        )

    async def _handle_remove_mcp(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.loader import save_mcp_servers

        from kryth.bridge.canonical import mutation_result

        name = str(payload.get("name") or "").strip()
        if not name or name not in self.config.mcp_servers:
            await self.emit(
                "command_result",
                {
                    "command": "remove_mcp",
                    "ok": False,
                    "message": f"Unknown MCP server: {name}",
                    "data": mutation_result(
                        ok=False,
                        error_code="mcp_not_found",
                        message=f"Unknown MCP server: {name}",
                    ),
                },
                request_id=rid,
            )
            return
        removed_cfg = self.config.mcp_servers.pop(name)
        try:
            from config import keyring_store

            env_keys = list((getattr(removed_cfg, "env", {}) or {}).keys())
            if env_keys:
                keyring_store.delete_mcp_secrets(name, env_keys)
        except Exception:
            pass
        save_mcp_servers(self.config.mcp_servers, cwd=self.config.cwd)
        session = self._agent.session if self._agent and self._agent.session else None
        mgr = getattr(session, "mcp_manager", None)
        registry = getattr(session, "tool_registry", None)
        if mgr:
            try:
                await mgr.disconnect_server(name)
            except Exception:
                pass
        if registry is not None and hasattr(registry, "deactivate_mcp_server"):
            try:
                registry.deactivate_mcp_server(name)
            except Exception:
                pass
        from kryth.bridge.canonical import mcp_stub, mutation_result

        self._refresh_live_system_prompt()
        await self.emit(
            "command_result",
            {
                "command": "remove_mcp",
                "ok": True,
                "data": mutation_result(
                    ok=True,
                    item=mcp_stub(name),
                    message=f"Removed MCP server '{name}'.",
                    name=name,
                ),
            },
            request_id=rid,
        )

    async def _handle_toggle_mcp(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.loader import save_mcp_servers

        from kryth.bridge.canonical import mutation_result

        name = str(payload.get("name") or "").strip()
        if not name or name not in self.config.mcp_servers:
            await self.emit(
                "command_result",
                {
                    "command": "toggle_mcp",
                    "ok": False,
                    "message": f"Unknown MCP server: {name}",
                    "data": mutation_result(
                        ok=False,
                        error_code="mcp_not_found",
                        message=f"Unknown MCP server: {name}",
                    ),
                },
                request_id=rid,
            )
            return
        cfg = self.config.mcp_servers[name]
        enabled = bool(payload.get("enabled", not cfg.enabled))
        cfg.enabled = enabled
        save_mcp_servers(self.config.mcp_servers, cwd=self.config.cwd)
        mgr = self._agent.session.mcp_manager if self._agent and self._agent.session else None
        if mgr:
            try:
                if enabled:
                    await mgr.connect_server(name, cfg)
                else:
                    await mgr.disconnect_server(name)
            except Exception:
                pass
        from kryth.bridge.canonical import canonical_mcp, mutation_result

        self._refresh_live_system_prompt()
        client = mgr.get_client(name) if mgr and hasattr(mgr, "get_client") else None
        item = canonical_mcp(
            {
                "name": name,
                "enabled": enabled,
                "transport": str(cfg.transport),
                "command": cfg.command,
                "args": list(cfg.args or []),
                "url": cfg.url,
                "status": (
                    str(getattr(getattr(client, "status", None), "value", "disconnected"))
                    if client is not None and enabled
                    else "disconnected"
                ),
                "last_error": getattr(client, "last_error", None) if client else None,
            }
        )
        await self.emit(
            "command_result",
            {
                "command": "toggle_mcp",
                "ok": True,
                "data": mutation_result(
                    ok=True,
                    item=item,
                    message=f"MCP server '{name}' {'enabled' if enabled else 'disabled'}.",
                    name=name,
                    enabled=enabled,
                ),
            },
            request_id=rid,
        )

    async def _handle_test_mcp(self, payload: dict[str, Any], rid: str | None) -> None:
        session = self._agent.session if self._agent and self._agent.session else None
        mgr = getattr(session, "mcp_manager", None)
        registry = getattr(session, "tool_registry", None)
        if mgr is None:
            await self.emit(
                "command_result",
                {
                    "command": "test_mcp",
                    "ok": False,
                    "data": {"name": str(payload.get("name") or ""), "status": "error", "tools": 0, "tool_count": 0, "discovered_tools": []},
                    "message": "Agent session is not initialized yet.",
                },
                request_id=rid,
            )
            return
        temporary = False
        try:
            if payload.get("raw_json") or payload.get("command") or payload.get("url"):
                entries = self._mcp_configs_from_payload(payload)
                temporary = True
            else:
                name = str(payload.get("name") or "").strip()
                cfg = self.config.mcp_servers.get(name)
                if not cfg:
                    raise ValueError(f"MCP server '{name}' is not configured.")
                entries = [(name, cfg)]
        except ValueError as exc:
            await self.emit(
                "command_result",
                {
                    "command": "test_mcp",
                    "ok": False,
                    "data": {"name": str(payload.get("name") or ""), "status": "error", "tools": 0, "tool_count": 0, "discovered_tools": []},
                    "message": str(exc),
                },
                request_id=rid,
            )
            return
        name, cfg = entries[0]
        client = None
        error_detail = ""
        try:
            client = await mgr.connect_server(name, cfg)
        except Exception as exc:
            error_detail = str(exc)
            client = mgr.get_client(name) if hasattr(mgr, "get_client") else None
        status_value = str(getattr(getattr(client, "status", None), "value", "error"))
        ok = client is not None and status_value == "connected"
        tools_meta: list[dict[str, Any]] = []
        if client is not None:
            try:
                tools_meta = [mgr._tool_summary(t) for t in client.tools]
            except Exception:
                tools_meta = []
        message = (
            f"Connected to {name} ({len(tools_meta)} tools)"
            if ok
            else f"Failed to connect to {name}: {getattr(client, 'last_error', None) or error_detail or status_value}"
        )
        # Test connections are a handshake only: never leave a temp client running.
        try:
            await mgr.disconnect_server(name)
        except Exception:
            pass
        if registry is not None and hasattr(registry, "deactivate_mcp_server"):
            try:
                registry.deactivate_mcp_server(name)
            except Exception:
                pass
        if temporary:
            try:
                from config import keyring_store

                env_keys = list((getattr(cfg, "env", {}) or {}).keys())
                if env_keys:
                    keyring_store.delete_mcp_secrets(name, env_keys)
            except Exception:
                pass
        from kryth.bridge.canonical import canonical_mcp, mutation_result

        canonical_status = canonical_mcp(
            {
                "name": name,
                "enabled": bool(getattr(cfg, "enabled", True)),
                "status": status_value,
                "auth_required": bool(getattr(client, "auth_required", False)) if client else False,
                "last_error": getattr(client, "last_error", None) if client else error_detail,
            }
        )
        await self.emit(
            "command_result",
            {
                "command": "test_mcp",
                "ok": ok,
                "data": mutation_result(
                    ok=ok,
                    item=canonical_status,
                    error_code=None if ok else "mcp_connect_failed",
                    message=message,
                    name=name,
                    status=status_value,
                    tools=len(tools_meta),
                    tool_count=len(tools_meta),
                    discovered_tools=tools_meta,
                ),
                "message": message,
            },
            request_id=rid,
        )

    async def _handle_disconnect_mcp(self, payload: dict[str, Any], rid: str | None) -> None:
        name = str(payload.get("name") or "").strip()
        session = self._agent.session if self._agent and self._agent.session else None
        mgr = getattr(session, "mcp_manager", None)
        registry = getattr(session, "tool_registry", None)
        from kryth.bridge.canonical import mutation_result

        if not name or mgr is None:
            msg = "MCP server name is required." if not name else "Agent session is not initialized yet."
            await self.emit(
                "command_result",
                {
                    "command": "disconnect_mcp",
                    "ok": False,
                    "message": msg,
                    "data": mutation_result(
                        ok=False,
                        error_code="mcp_name_required" if not name else "session_unavailable",
                        message=msg,
                    ),
                },
                request_id=rid,
            )
            return
        try:
            await mgr.disconnect_server(name)
        except Exception as exc:
            await self.emit(
                "command_result",
                {
                    "command": "disconnect_mcp",
                    "ok": False,
                    "message": str(exc),
                    "data": mutation_result(ok=False, error_code="mcp_disconnect_failed", message=str(exc)),
                },
                request_id=rid,
            )
            return
        if registry is not None and hasattr(registry, "deactivate_mcp_server"):
            try:
                registry.deactivate_mcp_server(name)
            except Exception:
                pass
        from kryth.bridge.canonical import mcp_stub, mutation_result

        cfg = self.config.mcp_servers.get(name) if getattr(self, "config", None) else None
        item = mcp_stub(
            name,
            enabled=bool(getattr(cfg, "enabled", True)) if cfg is not None else True,
            status="disconnected",
        )
        await self.emit(
            "command_result",
            {
                "command": "disconnect_mcp",
                "ok": True,
                "data": mutation_result(
                    ok=True,
                    item=item,
                    message=f"Disconnected '{name}'.",
                    name=name,
                ),
                "message": f"Disconnected '{name}'.",
            },
            request_id=rid,
        )

    async def _handle_set_mcp_pool_config(self, payload: dict[str, Any], rid: str | None) -> None:
        from config.loader import save_mcp_pool_config, save_mcp_servers

        changed: dict[str, Any] = {}
        try:
            if payload.get("max_active_mcp_servers") is not None:
                value = max(1, int(payload["max_active_mcp_servers"]))
                self.config.max_active_mcp_servers = value
                changed["max_active_mcp_servers"] = value
            idle_value = payload.get("idle_timeout_sec")
            if idle_value is None:
                idle_value = payload.get("mcp_idle_timeout_sec")
            if idle_value is not None:
                idle = max(0, int(idle_value))
                if hasattr(self.config, "mcp_idle_timeout_sec"):
                    setattr(self.config, "mcp_idle_timeout_sec", idle)
                for server_cfg in self.config.mcp_servers.values():
                    server_cfg.idle_timeout_sec = idle
                changed["idle_timeout_sec"] = idle
            save_mcp_pool_config(self.config.max_active_mcp_servers, cwd=self.config.cwd)
            if self.config.mcp_servers:
                save_mcp_servers(self.config.mcp_servers, cwd=self.config.cwd)
        except Exception as exc:
            await self.emit(
                "command_result",
                {"command": "set_mcp_pool_config", "ok": False, "message": str(exc)},
                request_id=rid,
            )
            return
        await self.emit(
            "command_result",
            {"command": "set_mcp_pool_config", "ok": True, "data": changed},
            request_id=rid,
        )

    async def _handle_list_memories(self, payload: dict[str, Any], rid: str | None) -> None:
        from tools.memory.store import PersistentMemoryStore

        limit = int(payload.get("limit") or 50)
        store = PersistentMemoryStore(self.config.cwd)
        items = store.recent(limit=limit)
        await self.emit(
            "command_result",
            {"command": "list_memories", "ok": True, "data": {"memories": items}},
            request_id=rid,
        )

    async def _handle_search_memories(self, payload: dict[str, Any], rid: str | None) -> None:
        from tools.memory.store import PersistentMemoryStore

        query = str(payload.get("query") or "").strip()
        limit = int(payload.get("limit") or 20)
        store = PersistentMemoryStore(self.config.cwd)
        items = store.search(query, limit=limit)
        await self.emit(
            "command_result",
            {"command": "search_memories", "ok": True, "data": {"memories": items}},
            request_id=rid,
        )

    async def _handle_delete_memory(self, payload: dict[str, Any], rid: str | None) -> None:
        from tools.memory.store import PersistentMemoryStore

        memory_id = int(payload.get("id") or 0)
        store = PersistentMemoryStore(self.config.cwd)
        ok = store.delete(memory_id) if memory_id > 0 else False
        await self.emit(
            "command_result",
            {"command": "delete_memory", "ok": ok, "data": {"id": memory_id}},
            request_id=rid,
        )


def _extract_base64_documents(text: str) -> str:
    """Replace base64-encoded <file> blocks with extracted readable text."""
    import re
    from pathlib import Path

    from utils.paths import extract_document_from_base64

    pattern = re.compile(
        r'<file\s+name="([^"]+)"\s+encoding="base64"\s*>(.*?)</file>',
        re.DOTALL | re.IGNORECASE,
    )

    def _repl(match: re.Match[str]) -> str:
        name = match.group(1)
        payload = (match.group(2) or "").strip()
        suffix = Path(name).suffix
        extracted = extract_document_from_base64(payload, suffix or name)
        if not str(extracted or "").strip():
            return match.group(0)
        return f"[File: {name}]\n{extracted}"

    return pattern.sub(_repl, text)


def _resolve_at_mentions(text: str, cwd: str) -> str:
    """Resolve @file mentions by injecting the referenced file's contents."""
    import re
    from pathlib import Path

    from utils.paths import extract_document_text

    def _repl(match: re.Match[str]) -> str:
        name = match.group(1)
        # Avoid directory traversal and absolute paths from mentions.
        if Path(name).is_absolute() or ".." in Path(name).parts:
            return match.group(0)
        candidate = Path(cwd) / name
        if not candidate.is_file():
            return match.group(0)
        extracted = extract_document_text(candidate)
        return f"[File: {name}]\n{extracted}"

    # A mention is @ followed by a filename-like token. The lookbehind keeps
    # email addresses (user@domain.com) and similar constructs untouched.
    return re.sub(r"(?<![\w])@([A-Za-z0-9][A-Za-z0-9_./-]*\.[A-Za-z0-9]+)", _repl, text)
