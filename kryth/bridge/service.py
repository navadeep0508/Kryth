"""Transport-agnostic application service wrapping KRYTH's Python agent engine.

Both the OpenTUI terminal client and the Vulcan Code desktop frontend talk to
this exact service via structured JSON events and commands.
"""

from __future__ import annotations

import asyncio
from collections import deque
import os
from pathlib import Path
import re
from typing import Any, Awaitable, Callable
import uuid

from agent.agent import Agent
from agent.events import AgentEvent, AgentEventType
from agent.store import SessionMeta, SessionStore
from config.config import ApprovalPolicy, Config, ExecutionMode
from config.loader import get_config_dir, load_config, save_model_name
from config.setup_wizard import SetupWizard
from context.compaction import ChatCompactor
from tools.base import InterruptionType, ToolConfirmation
from utils.paths import display_path_relative_to_cwd
from utils.text import estimate_request_tokens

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
    "manual": ExecutionMode.MANUAL,
    "plan": ExecutionMode.PLAN,
    "accept-edits": ExecutionMode.ACCEPT_EDITS,
    "accept_edits": ExecutionMode.ACCEPT_EDITS,
}

POLICY_MAP: dict[str, ApprovalPolicy] = {
    "on_request": ApprovalPolicy.ON_REQUEST,
    "on_fail": ApprovalPolicy.ON_FAIL,
    "auto": ApprovalPolicy.AUTO,
    "auto_edit": ApprovalPolicy.AUTO_EDIT,
    "never": ApprovalPolicy.NEVER,
    "yolo": ApprovalPolicy.YOLO,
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
        self._shutting_down = False

        self._session_approved: set[str] = set()
        self._pending_approvals: dict[str, tuple[asyncio.Future[str], str]] = {}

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
        self._pending_approval_payload: dict[str, Any] | None = None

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
        if self._progress_drain_task is None or self._progress_drain_task.done():
            self._progress_drain_task = asyncio.create_task(self._drain_progress_queue())
        await self._open_agent(resume=self._resume)
        await self._flush_progress()
        await self.emit("session_ready", self._build_state_snapshot())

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

        agent = Agent(
            self.config,
            confirmation_callback=self._confirm_tool,
            progress_callback=sync_progress,
            resume=resume,
        )
        await agent.__aenter__()
        self._agent = agent
        self._sync_plan_from_agent()

    async def close(self) -> None:
        """Cancel active turn, fail-close approvals, checkpoint, and close Agent."""
        self._shutting_down = True
        self._cancel_pending_approvals("cancel")
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
            try:
                await self._turn_task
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
            "pending_approval": self._pending_approval_payload,
            "seq": self._seq,
            "service_epoch": self.service_epoch,
            "started_at": self.started_at,
            "pid": os.getpid(),
            "protocol_version": PROTOCOL_VERSION,
            "upgrade_notice": self._upgrade_notice,
        }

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

    @staticmethod
    def _confirmation_signature(confirmation: ToolConfirmation) -> str:
        return "|".join([confirmation.tool_name, confirmation.command or ""])

    async def _confirm_tool(self, confirmation: ToolConfirmation) -> bool:
        signature = self._confirmation_signature(confirmation)
        if signature in self._session_approved:
            await self.emit(
                "notice",
                {
                    "level": "info",
                    "message": f"Previously approved for this session: {confirmation.tool_name}",
                },
            )
            return True

        request_id = uuid.uuid4().hex[:12]
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        self._pending_approvals[request_id] = (future, signature)

        diff_text = confirmation.diff.create_diff() if confirmation.diff else None
        affected_paths = [str(p) for p in confirmation.affected_paths]
        diff_attachments = (
            [
                FileDiffAttachment.from_diff(
                    str(confirmation.diff.path) if getattr(confirmation.diff, "path", None) else (affected_paths[0] if affected_paths else ""),
                    diff_text,
                    is_new_file=bool(confirmation.diff.is_new_file),
                ).to_dict()
            ]
            if confirmation.diff and diff_text
            else []
        )
        session_scope = (
            "This KRYTH session: this exact command only."
            if confirmation.command
            else f"This KRYTH session: future {confirmation.tool_name} requests."
        )

        self._agent_state = "awaiting_approval"
        approval_payload = {
            "request_id": request_id,
            "tool_name": confirmation.tool_name,
            "description": confirmation.description,
            "command": confirmation.command,
            "affected_paths": affected_paths,
            "diff": diff_text,
            "attachments": diff_attachments,
            "is_new_file": bool(
                confirmation.diff and confirmation.diff.is_new_file
            ),
            "is_dangerous": confirmation.is_dangerous,
            "risk_level": confirmation.risk_level,
            "shell_type": confirmation.shell_type,
            "params": confirmation.params,
            "session_scope": session_scope,
        }
        self._pending_approval_payload = approval_payload
        await self.emit("approval_request", approval_payload)

        try:
            action = await future
        except asyncio.CancelledError:
            self._pending_approval_payload = None
            await self.emit(
                "approval_resolved",
                {
                    "request_id": request_id,
                    "action": "cancel",
                    "approved": False,
                    "session_scoped": False,
                },
            )
            raise
        finally:
            self._pending_approvals.pop(request_id, None)
            if self._pending_approval_payload and self._pending_approval_payload.get("request_id") == request_id:
                self._pending_approval_payload = None
            if self._agent_state == "awaiting_approval":
                self._agent_state = "running"

        if action == "allow_session":
            self._session_approved.add(signature)
        approved = action in {"allow_once", "allow_session"}

        await self.emit(
            "approval_resolved",
            {
                "request_id": request_id,
                "action": action,
                "approved": approved,
                "session_scoped": action == "allow_session",
            },
        )
        return approved

    def _cancel_pending_approvals(self, action: str = "cancel") -> None:
        for _req_id, (future, _sig) in list(self._pending_approvals.items()):
            if not future.done():
                future.set_result(action)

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
                                "approvals": True,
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

            if t == "get_session_history":
                await self._handle_get_session_history(p, rid)
                return True

            if t == "get_state":
                await self.emit(
                    "state_snapshot",
                    self._build_state_snapshot(),
                    request_id=rid,
                )
                return True

            if t == "submit_prompt":
                await self._handle_submit_prompt(str(p.get("message") or ""), rid)
                return True

            if t == "interrupt":
                await self._handle_interrupt(rid)
                return True

            if t == "approval_response":
                await self._handle_approval_response(p, rid)
                return True

            if t == "set_mode":
                await self._handle_set_mode(p, rid)
                return True

            if t == "set_approval_policy":
                await self._handle_set_approval_policy(p, rid)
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

            if t == "list_sessions":
                await self._handle_list_sessions(p, rid)
                return True

            if t == "resume_session":
                await self._handle_resume_session(p, rid)
                return True

            if t == "delete_session":
                await self._handle_delete_session(p, rid)
                return True

            if t == "clear_session":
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

            if t == "list_providers":
                await self._handle_list_providers(rid)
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

    async def _handle_submit_prompt(self, message: str, rid: str | None) -> None:
        async with self._session_lock:
            text = message.strip()
            if not text:
                await self.emit(
                    "command_result",
                    {"command": "submit_prompt", "ok": False, "message": "Empty prompt."},
                    request_id=rid,
                )
                return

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

            self._turn_task = asyncio.create_task(self._execute_turn(text))
            await self.emit(
                "command_result",
                {"command": "submit_prompt", "ok": True},
                request_id=rid,
            )

    async def _execute_turn(self, message: str) -> None:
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

        # Reset or reload plan state just like legacy Repl._reset_plan()
        self._reset_plan_before_turn(agent)

        self._agent_state = "thinking"
        interrupted = False

        try:
            async for event in agent.run(message):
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
            if not interrupted:
                self._agent_state = "idle"
            self._active_call_id = None
            self._active_tool_name = None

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
            self._agent_state = "thinking"
            turns = self._agent.session.turns if self._agent and self._agent.session else 0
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

        elif et == AgentEventType.TEXT_DELTA:
            self._agent_state = "responding"
            await self.emit("text_delta", data)

        elif et == AgentEventType.TEXT_COMPLETE:
            await self.emit("text_complete", data)

        elif et == AgentEventType.TOOL_CALL_START:
            call_id = str(data.get("call_id", ""))
            name = str(data.get("name", "unknown"))
            args = data.get("arguments") or {}
            self._active_call_id = call_id
            self._active_tool_name = name
            self._call_arguments[call_id] = dict(args)
            self._agent_state = "running"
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
            await self.emit("agent_error", data)

    async def _handle_interrupt(self, rid: str | None) -> None:
        self._cancel_pending_approvals("cancel")
        cancelled = False
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
            cancelled = True
        await self.emit(
            "command_result",
            {"command": "interrupt", "ok": True, "data": {"cancelled": cancelled}},
            request_id=rid,
        )

    async def _handle_approval_response(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        req_id = str(payload.get("request_id") or "")
        action = str(payload.get("action") or "reject").lower()
        if action not in {"allow_once", "allow_session", "reject", "cancel"}:
            action = "reject"

        entry = self._pending_approvals.get(req_id)
        if entry is None:
            await self.emit(
                "command_result",
                {
                    "command": "approval_response",
                    "ok": False,
                    "message": f"No pending approval matches '{req_id}'.",
                },
                request_id=rid,
            )
            return

        future, _sig = entry
        if not future.done():
            future.set_result(action)

        await self.emit(
            "command_result",
            {
                "command": "approval_response",
                "ok": True,
                "data": {"request_id": req_id, "action": action},
            },
            request_id=rid,
        )

    async def _handle_set_mode(self, payload: dict[str, Any], rid: str | None) -> None:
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
            self._agent.session.approval_manager.execution_mode = new_mode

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

    async def _handle_set_approval_policy(
        self, payload: dict[str, Any], rid: str | None
    ) -> None:
        raw = str(payload.get("policy") or "").lower().strip()
        if raw not in POLICY_MAP:
            await self.emit(
                "command_result",
                {
                    "command": "set_approval_policy",
                    "ok": False,
                    "message": (
                        f"Unknown policy: {raw}. Available: "
                        "on_request, on_fail, auto, auto_edit, never, yolo"
                    ),
                },
                request_id=rid,
            )
            return

        new_policy = POLICY_MAP[raw]
        self.config.approval = new_policy
        if self._agent and self._agent.session:
            self._agent.session.approval_manager.approval_policy = new_policy

        data = {
            "approval_policy": new_policy.value,
            "label": new_policy.label,
            "summary": new_policy.summary,
            "risk": new_policy.risk,
        }
        await self.emit("approval_policy_changed", data)
        await self.emit(
            "command_result",
            {"command": "set_approval_policy", "ok": True, "data": data},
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
        if self._agent and self._agent.session:
            from client.llm_client import LLMClient

            old_client = self._agent.session.client
            new_client = LLMClient(config=self.config)
            self._agent.session.client = new_client
            if getattr(self._agent.session, "chat_compactor", None) is not None:
                self._agent.session.chat_compactor.client = new_client
            if old_client:
                await old_client.close()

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
        reasoning = self.config.reasoning
        if option in {"on", "show"}:
            reasoning.enabled = True
            reasoning.visible = True
        elif option in {"off", "hide"}:
            reasoning.visible = False
        elif option in {"minimal", "low", "medium", "high"}:
            reasoning.enabled = True
            reasoning.visible = True
            reasoning.effort = option  # type: ignore[assignment]
            reasoning.max_tokens = None
        elif option == "none":
            reasoning.enabled = False
            reasoning.visible = False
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
        self._session_approved.clear()
        self._context_tokens = 0
        self._context_state = None
        self._turn_tokens = 0
        self._last_turn_tokens = 0

        await self._open_agent(resume=None)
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
            limit = max(1, min(int(payload.get("limit") or 50), 200))
        except (TypeError, ValueError):
            limit = 50
        try:
            raw_offset = payload.get("offset")
            offset = max(0, int(raw_offset)) if raw_offset is not None else 0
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
        if session.context_manager is None or session.context_manager.message_count == 0:
            await self.emit(
                "command_result",
                {"command": "save_checkpoint", "ok": False, "message": "Nothing to save yet."},
                request_id=rid,
            )
            return
        label = str(payload.get("label") or "").strip() or None
        cp = session.save_checkpoint(label=label, auto=False)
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

            session.restore(record)
            session.save_checkpoint(label=f"rewound to {target.label}", auto=False)
            snap = self._build_state_snapshot()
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

            instructions = str(payload.get("instructions") or "").strip() or None
            task_snapshot = session.development_supervisor.state.get("task_checkpoint") or {}
            compactor = ChatCompactor(session.client, self.config)
            result = await compactor.compact(
                cm,
                preservation_instructions=instructions,
                task_snapshot=task_snapshot if task_snapshot.get("task_id") else None,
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
        clients = (
            self._agent.session.mcp_manager.clients
            if self._agent and self._agent.session
            else []
        )
        items = [
            {
                "name": client.name,
                "status": client.status.value,
                "tools": len(client.tools),
            }
            for client in clients
        ]
        await self.emit(
            "command_result",
            {"command": "list_mcp", "ok": True, "data": {"clients": items}},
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
        defaults = wizard.select_provider_defaults(provider)
        base_url = self.config.base_url or defaults.get("base_url", "")
        api_key = self.config.api_key or ""
        models = await wizard.fetch_models(provider, base_url, api_key)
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
        policy = self.config.approval
        mode = self.config.execution_mode
        data = {
            "model": self.config.model_name,
            "provider": self.config.providers.active_name or "none",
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
