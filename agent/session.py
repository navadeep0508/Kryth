import asyncio
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable

from agent.store import (
    Checkpoint,
    SessionEventLog,
    SessionMeta,
    SessionRecord,
    SessionStore,
    UNTITLED,
    make_title,
)
from utils.development_supervisor import DevelopmentSupervisor
from utils.shadow_git import ShadowGitManager
from tools.memory.store import PersistentMemoryStore
from client.llm_client import LLMClient
from client.response import TokenUsage
from config.config import Config, ExecutionMode
from config.loader import get_data_dir
from context.compaction import ChatCompactor
from context.loop_detector import LoopDetector
from context.manager import ContextManager
from context.project_context import (
    build_project_context,
    validate_and_build_project_context,
)
from context.workspace import validate_workspace
from hooks.hook_system import HookSystem

logger = logging.getLogger(__name__)
from safety.approval import ApprovalManager
from safety.audit import ApprovalAuditLog
from tools.browser.manager import BrowserManager
from tools.browser.task_state import BrowserTaskManager
from tools.browser.permission_manager import BrowserPermissionManager
from tools.browser.interaction_request import BrowserInteractionRegistry
from tools.browser.autonomous_executor import BrowserAutonomousExecutor
from tools.discovery import ToolDiscoveryManager
from tools.mcp.manager import MCPManager
from tools.registry import create_default_registry
from datetime import datetime

class Session:
    def __init__(self, config: Config):
        self.config = config
        self.development_supervisor = DevelopmentSupervisor(config.cwd)
        self.shadow_git = ShadowGitManager(config.cwd, get_data_dir())
        self.persistent_memory = PersistentMemoryStore(config.cwd, get_data_dir())
        self.client = LLMClient(
            config=config,
        )
        self.context_manager: ContextManager | None = None
        self.tool_registry = create_default_registry(config)
        self.discovery_manager = ToolDiscoveryManager(
            self.config,
            self.tool_registry
        )
        self.mcp_manager = MCPManager(
            self.config
        )
        self.browser_manager = BrowserManager(
            config=self.config,
            mcp_manager=self.mcp_manager,
            tool_registry=self.tool_registry,
        )
        # KRYTH Browser 3.0 autonomous task infrastructure.
        from pathlib import Path
        _ = Path
        self.browser_task_manager = BrowserTaskManager(storage_dir=None)
        self.browser_permission_manager = BrowserPermissionManager(
            confirmation_callback=None,
        )
        self.browser_interaction_registry = BrowserInteractionRegistry()
        self.browser_autonomous_executor = BrowserAutonomousExecutor(
            task_manager=self.browser_task_manager,
            permission_manager=self.browser_permission_manager,
            interaction_registry=self.browser_interaction_registry,
            browser_tool=self.tool_registry.get("browser"),
            approval_manager=None,
        )
        setup_tool = self.tool_registry.get("browser_setup")
        if setup_tool is not None and hasattr(setup_tool, "set_browser_manager"):
            setup_tool.set_browser_manager(self.browser_manager)
        plan_tool = self.tool_registry.get("browser_execute_plan")
        if plan_tool is not None and hasattr(plan_tool, "set_browser_manager"):
            plan_tool.set_browser_manager(self.browser_manager)
        mcp_search = self.tool_registry.get("mcp_search")
        if mcp_search is not None and hasattr(mcp_search, "set_mcp_manager"):
            mcp_search.set_mcp_manager(self.mcp_manager)
        mcp_activate = self.tool_registry.get("mcp_activate")
        if mcp_activate is not None and hasattr(mcp_activate, "set_context"):
            mcp_activate.set_context(self.mcp_manager, self.tool_registry)
        self.chat_compactor = ChatCompactor(self.client, config)
        self.approval_manager = ApprovalManager(
            self.config.approval,
            self.config.cwd,
            execution_mode=self.config.execution_mode,
            approval_timeout=getattr(self.config, "approval_timeout", 600.0),
            audit_log=ApprovalAuditLog(),
        )
        # Active per-turn task-scoped authorization id (see Agent.run).
        self.current_authorization_id: str | None = None
        if plan_tool is not None and hasattr(plan_tool, "set_approval_manager"):
            plan_tool.set_approval_manager(self.approval_manager)
        # Wire approval manager into browser permission/executor infrastructure.
        self.browser_permission_manager._confirmation_callback = None
        if hasattr(self.browser_permission_manager, "set_approval_manager"):
            self.browser_permission_manager.set_approval_manager(self.approval_manager)
        self.browser_autonomous_executor.approval_manager = self.approval_manager
        # Wire autonomous task tool.
        from tools.browser.autonomous_task_tool import BrowserAutonomousTaskTool
        for t in self.tool_registry.get_tools():
            if isinstance(t, BrowserAutonomousTaskTool):
                t.set_browser_manager(self.browser_manager)
                t.set_approval_manager(self.approval_manager)
                t.set_internal_browser_tool(self.tool_registry.get("browser"))
                try:
                    t.set_llm_client(LLMClient(self.config))
                except Exception:
                    pass
        self.loop_detector = LoopDetector()
        self.hook_system = HookSystem(config)
        self.session_id = str(uuid.uuid4()) # Unique identifiers to resume sessions
        self.execution_mode: ExecutionMode = self.config.execution_mode
        self.workspace = validate_workspace(config.cwd)
        # A new session starts with no read/mutated file history, so no guard
        # or verification state leaks in from an earlier chat.
        try:
            from agent.harness.session_state import reset_session_state

            reset_session_state(config.cwd)
        except Exception:
            pass
        self.project_context = None  # set during initialize()
        self.project_context_hint: str | None = None  # ambiguity hint, if any
        self.workspace_confirmed: bool = False
        self.created_at = datetime.now()
        self.updated_at = datetime.now()

        self.store = SessionStore()
        self.event_log = SessionEventLog(self.session_id, root=self.store.root)
        self.title = UNTITLED
        self.resumed_from: SessionRecord | None = None

        # Whether this session may pick up the workspace's unfinished task
        # checkpoint. A brand new conversation starts with this off so a stale
        # task from an earlier session never auto-resumes; ``reset`` keeps it
        # off and ``enable_task_resume`` turns it back on for an explicit
        # "resume that task" request.
        self._task_resume_enabled: bool = True

        self.last_usage: TokenUsage | None = None

        self.turn_usage = TokenUsage()
        self.context_budget_history: list[dict[str, Any]] = []

        self._turn_count = 0

        # Active mid-turn user input prompts awaiting frontend responses.
        self.pending_user_inputs: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.pending_user_input_payloads: dict[str, dict[str, Any]] = {}
        self.user_input_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None

        # Plan-review gate: Planning mode suspends the loop here until the UI
        # sends `plan_approved` / `plan_commented` / `plan_rejected`.
        self.pending_plan_reviews: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.pending_plan_review_payloads: dict[str, dict[str, Any]] = {}
        self.plan_review_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None

        # First-class Markdown artifacts (task / implementation_plan / walkthrough).
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.active_task_id: str | None = None
        self.task_counts: tuple[int, int] = (0, 0)

        self.pending_mcp_auths: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.pending_mcp_auth_payloads: dict[str, dict[str, Any]] = {}
        self.mcp_auth_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        # Optional bridge hook for MCP lifecycle events during background init.
        self.mcp_status_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        self._mcp_init_task: asyncio.Task[None] | None = None

        ask_tool = self.tool_registry.get("ask_user")
        if ask_tool is not None and hasattr(ask_tool, "set_requester"):
            ask_tool.set_requester(self.request_user_input)
        if mcp_activate is not None and hasattr(mcp_activate, "set_auth_requester"):
            mcp_activate.set_auth_requester(self.request_mcp_auth)
        self.mcp_manager.set_user_input_requester(self.request_user_input)
        self._wire_artifact_tools()

        # What the last checkpoint held, so exiting does not write a duplicate.
        self._saved_signature: tuple[int, int] | None = None

    # -- First-class artifacts -------------------------------------------

    def _wire_artifact_tools(self) -> None:
        """Attach session identity and callbacks to the artifact tools."""
        update_tool = self.tool_registry.get("update_artifact")
        if update_tool is not None and hasattr(update_tool, "set_session_hooks"):
            update_tool.set_session_hooks(
                session_id_provider=lambda: self.session_id,
                on_artifact_updated=self.record_artifact,
            )
        review_tool = self.tool_registry.get("request_plan_review")
        if review_tool is not None and hasattr(review_tool, "set_session_hooks"):
            review_tool.set_session_hooks(
                requester=self.request_plan_review,
                mode_provider=lambda: self.execution_mode,
                artifact_provider=lambda artifact_type: self.artifacts.get(artifact_type),
                session_id_provider=lambda: self.session_id,
            )

    def record_artifact(self, metadata: dict[str, Any]) -> None:
        """Persist artifact metadata and track the active `[/]` checklist item."""
        artifact_type = str(metadata.get("artifact_type") or "")
        if artifact_type:
            self.artifacts[artifact_type] = dict(metadata)
        if artifact_type == "task":
            self.active_task_id = (
                str(metadata.get("active_task_id"))
                if metadata.get("active_task_id")
                else None
            )
            checklist = metadata.get("checklist")
            if isinstance(checklist, list):
                done = sum(
                    1
                    for item in checklist
                    if isinstance(item, dict) and item.get("status") == "completed"
                )
                self.task_counts = (done, len(checklist))

    def get_artifact(self, artifact_type: str) -> dict[str, Any] | None:
        return self.artifacts.get(artifact_type)

    async def request_plan_review(
        self,
        *,
        summary: str,
        plan_path: str = "",
        task_path: str = "",
        plan_content: str = "",
        call_id: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Suspend Planning mode until the user approves or comments on the plan.

        A missing UI, a timeout or an interruption resolves to *not approved* so
        the agent can never mutate the codebase on an unanswered plan.
        """
        req_id = request_id or f"plan-{uuid.uuid4().hex[:12]}"
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        payload: dict[str, Any] = {
            "session_id": self.session_id,
            "request_id": req_id,
            "summary": summary,
            "plan_path": plan_path,
            "task_path": task_path,
            "plan_content": plan_content,
            **({"call_id": call_id} if call_id else {}),
        }
        self.pending_plan_reviews[req_id] = future
        self.pending_plan_review_payloads[req_id] = payload
        try:
            if self.plan_review_callback is not None:
                await self.plan_review_callback(payload)
            timeout = float(getattr(self.config, "interaction_timeout", 300.0) or 300.0)
            try:
                response = await asyncio.wait_for(future, timeout=timeout)
            except asyncio.TimeoutError:
                if not future.done():
                    future.cancel("Timed out waiting for plan review.")
                response = {
                    "approved": False,
                    "action": "plan_timeout",
                    "comments": [],
                    "timed_out": True,
                }
            # `Proceed` is what unlocks implementation edits in Planning mode;
            # without this the approval manager stays read-only for the whole
            # session and every post-approval write is rejected.
            self._apply_plan_decision(response)
            return response
        finally:
            self.pending_plan_reviews.pop(req_id, None)
            self.pending_plan_review_payloads.pop(req_id, None)

    def _apply_plan_decision(self, response: dict[str, Any]) -> None:
        """Propagate an approved/rejected gate to the approval authority."""

        manager = getattr(self, "approval_manager", None)
        if manager is None:
            return
        if bool(response.get("approved")):
            manager.plan_approved = True
        else:
            manager.plan_approved = False

    def set_execution_mode(self, mode: ExecutionMode) -> None:
        """Keep the session and its approval authority on the same mode."""

        self.execution_mode = mode
        manager = getattr(self, "approval_manager", None)
        if manager is None:
            return
        setter = getattr(manager, "set_execution_mode", None)
        if callable(setter):
            setter(mode)
        else:
            manager.execution_mode = mode

    def begin_task_authorization(self, objective: str = "") -> str:
        """Authorize the current user objective for autonomous execution.

        The user's prompt is the authorization: ordinary in-scope operations
        proceed without per-action prompts. A new turn replaces the previous
        turn's authorization.
        """
        manager = getattr(self, "approval_manager", None)
        if manager is None:
            return ""
        previous = getattr(self, "current_authorization_id", None)
        if previous:
            manager.cancel_task(previous)
        task_id = f"turn-{uuid.uuid4().hex[:12]}"
        workspace = str(getattr(self.config, "cwd", "") or getattr(manager, "cwd", ""))
        manager.authorize_task(task_id, str(objective or ""), workspace)
        self.current_authorization_id = task_id
        return task_id

    def end_task_authorization(self) -> None:
        """Expire the current turn's task authorization."""
        manager = getattr(self, "approval_manager", None)
        task_id = getattr(self, "current_authorization_id", None)
        if manager is not None and task_id:
            manager.cancel_task(task_id)
        self.current_authorization_id = None

    def cancel_all_tasks(self) -> None:
        """Global Stop: revoke every task authorization and desktop control."""
        manager = getattr(self, "approval_manager", None)
        if manager is not None:
            manager.cancel_all_tasks()
        self.current_authorization_id = None

    def resolve_plan_review(
        self,
        request_id: str,
        *,
        action: str = "plan_approved",
        approved: bool | None = None,
        comments: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Resume a suspended plan review with the user's decision."""
        future = self.pending_plan_reviews.get(request_id)
        if future is None or future.done():
            return False
        resolved = bool(approved) if approved is not None else action == "plan_approved"
        future.set_result(
            {
                "approved": resolved,
                "action": action,
                "comments": list(comments or []),
            }
        )
        return True

    def cancel_pending_plan_reviews(self, reason: str = "Plan review cancelled.") -> int:
        cancelled = 0
        for req_id, future in list(self.pending_plan_reviews.items()):
            self.pending_plan_review_payloads.pop(req_id, None)
            if not future.done():
                future.cancel(reason)
                cancelled += 1
            self.pending_plan_reviews.pop(req_id, None)
        return cancelled

    async def request_user_input(
        self,
        *,
        question: str,
        options: list[str] | None = None,
        multi_select: bool = False,
        input_type: str = "text",
        allow_custom: bool = True,
        source: str = "ask_user",
        call_id: str | None = None,
        request_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Suspend the current turn until `resolve_user_input` settles `request_id`."""
        if getattr(self, "non_interactive", False):
            return {
                "answer": None,
                "skipped": True,
                "non_interactive": True,
                "reason": "Non-interactive subagent session skipped user prompt.",
            }
        req_id = request_id or f"ask-{uuid.uuid4().hex[:12]}"
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        payload: dict[str, Any] = {
            "session_id": self.session_id,
            "request_id": req_id,
            "question": question,
            "options": list(options or []),
            "multi_select": bool(multi_select),
            "input_type": input_type,
            "allow_custom": bool(allow_custom),
            "source": source,
            **({"call_id": call_id} if call_id else {}),
            **(extra or {}),
        }
        self.pending_user_inputs[req_id] = future
        self.pending_user_input_payloads[req_id] = payload
        try:
            if self.user_input_callback is not None:
                await self.user_input_callback(payload)
            timeout = float(getattr(self.config, "interaction_timeout", 300.0) or 300.0)
            try:
                return await asyncio.wait_for(future, timeout=timeout)
            except asyncio.TimeoutError:
                if not future.done():
                    future.cancel("Timed out waiting for user input.")
                return {
                    "answer": None,
                    "skipped": True,
                    "timed_out": True,
                    "reason": f"No user response within {timeout:g}s.",
                }
        finally:
            self.pending_user_inputs.pop(req_id, None)
            self.pending_user_input_payloads.pop(req_id, None)

    def resolve_user_input(
        self,
        request_id: str,
        answer: Any = None,
        *,
        skipped: bool = False,
    ) -> bool:
        """Resolve a pending `ask_user` / elicitation future so the loop resumes."""
        future = self.pending_user_inputs.get(request_id)
        if future is None or future.done():
            return False
        future.set_result({"answer": answer, "skipped": bool(skipped)})
        return True

    def cancel_pending_user_inputs(self, reason: str = "Session interrupted.") -> int:
        """Cancel all pending user input futures without leaving dangling tasks."""
        cancelled = 0
        for req_id, future in list(self.pending_user_inputs.items()):
            self.pending_user_input_payloads.pop(req_id, None)
            if not future.done():
                future.cancel(reason)
                cancelled += 1
            self.pending_user_inputs.pop(req_id, None)
        return cancelled

    async def request_mcp_auth(
        self,
        *,
        server_name: str,
        server_url: str = "",
        auth_type: str = "oauth",
        call_id: str | None = None,
    ) -> dict[str, Any]:
        """Suspend mid-turn `mcp_activate` until user completes sign-in or cancels."""
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        payload: dict[str, Any] = {
            "session_id": self.session_id,
            "server_name": server_name,
            "server_url": server_url,
            "auth_type": auth_type,
            "auth_url": None,
            "status": "bearer_required" if auth_type == "bearer" else "pending",
            "in_chat": True,
            **({"call_id": call_id} if call_id else {}),
        }
        self.pending_mcp_auths[server_name] = future
        self.pending_mcp_auth_payloads[server_name] = payload
        try:
            if self.mcp_auth_callback is not None:
                await self.mcp_auth_callback(payload)
            timeout = float(getattr(self.config, "interaction_timeout", 300.0) or 300.0)
            try:
                return await asyncio.wait_for(future, timeout=timeout)
            except asyncio.TimeoutError:
                if not future.done():
                    future.cancel("Timed out waiting for MCP authorization.")
                return {
                    "authorized": False,
                    "message": f"No authorization response within {timeout:g}s.",
                    "timed_out": True,
                }
        finally:
            self.pending_mcp_auths.pop(server_name, None)
            self.pending_mcp_auth_payloads.pop(server_name, None)

    def resolve_mcp_auth(
        self,
        server_name: str,
        *,
        authorized: bool,
        message: str | None = None,
    ) -> bool:
        """Resolve a suspended mid-turn MCP authentication future."""
        future = self.pending_mcp_auths.get(server_name)
        if future is None or future.done():
            return False
        future.set_result({"authorized": authorized, "message": message})
        return True

    def cancel_pending_mcp_auths(self, reason: str = "Session interrupted.") -> int:
        cancelled = 0
        for srv, future in list(self.pending_mcp_auths.items()):
            self.pending_mcp_auth_payloads.pop(srv, None)
            if not future.done():
                future.cancel(reason)
                cancelled += 1
            self.pending_mcp_auths.pop(srv, None)
        return cancelled

    async def initialize(self, progress: Callable[[str], None] | None = None) -> None:
        """Make the desktop UI interactive first, then connect MCP in the background.

        Core tools, the context manager and the repo map are ready before this
        method returns. MCP servers are connected by a background task so a
        slow or hanging server can never delay the workspace becoming usable.
        """

        def _step(label: str) -> None:
            if progress:
                progress(label)

        _step("initializing workspace")
        _step("registering MCP tools")
        _step("discovering tools")
        self.discovery_manager.discover()
        _step("building context manager")
        self.context_manager = ContextManager(
            config=self.config,
            user_memory=self._load_memory(),
            tools=self.tool_registry.get_tools(),
        )
        # Repo-map building and workspace project-context inspection are the
        # slowest parts of startup. Run them off the event loop in the
        # background so the bridge can accept connections and stream the UI
        # immediately; Agent.run awaits wait_for_warmup() before inspecting
        # project_context.
        _step("validating project context")
        self._warmup_task = asyncio.create_task(self._warmup_workspace())
        _step("starting MCP servers")
        self._mcp_init_task = asyncio.create_task(self._initialize_mcp_in_background())

    async def _warmup_workspace(self) -> None:
        started = time.perf_counter()
        try:
            await asyncio.to_thread(self._warmup_workspace_sync)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        logger.debug("session.warmup cwd=%s elapsed_ms=%.1f", self.config.cwd, (time.perf_counter() - started) * 1000)

    def _warmup_workspace_sync(self) -> None:
        try:
            if self.context_manager is not None:
                self.context_manager.build_repo_map(str(self.config.cwd))
        except Exception:
            pass
        try:
            self.refresh_project_context()
        except Exception:
            pass

    async def wait_for_warmup(self) -> None:
        """Wait until the deferred repo-map and project-context warmup is done."""
        task = getattr(self, "_warmup_task", None)
        if task is not None and not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

    def refresh_project_context(self) -> None:
        """Re-inspect the workspace directory and refresh project context."""
        self.workspace = validate_workspace(self.config.cwd)
        self.project_context, self.project_context_hint = (
            validate_and_build_project_context(self.config, self.config.cwd)
        )

    async def _emit_mcp_status(self, status: dict[str, Any]) -> None:
        callback = self.mcp_status_callback
        if callback is None:
            return
        try:
            await callback(status)
        except Exception:
            pass

    async def _initialize_mcp_in_background(self) -> None:
        """Connect eager MCP servers one by one with a per-server timeout."""
        try:
            self.mcp_manager._load_catalog_cache()
        except Exception:
            pass
        for name, cfg in list(self.config.mcp_servers.items()):
            if not getattr(cfg, "enabled", True) or not getattr(cfg, "eager", False):
                continue
            await self._emit_mcp_status({"name": name, "status": "connecting"})
            timeout = float(getattr(cfg, "startup_timeout", 10) or 10)
            try:
                await asyncio.wait_for(
                    self.mcp_manager.connect_server(name, cfg), timeout=timeout
                )
                try:
                    self.mcp_manager.register_tools(self.tool_registry)
                except Exception:
                    pass
                await self._emit_mcp_status({"name": name, "status": "connected"})
            except asyncio.TimeoutError:
                await self._emit_mcp_status(
                    {
                        "name": name,
                        "status": "failed",
                        "error": f"startup timed out after {timeout:g}s",
                    }
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self._emit_mcp_status(
                    {"name": name, "status": "failed", "error": str(exc)}
                )
        try:
            self.mcp_manager._initialized = True
        except Exception:
            pass

    async def wait_for_mcp_init(self) -> None:
        task = self._mcp_init_task
        if task is not None and not task.done():
            try:
                await task
            except asyncio.CancelledError:
                pass
    
    def _load_memory(self) -> str | None:

        data_dir = get_data_dir()

        data_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        path = data_dir / 'user_memory.json'

        lines: list[str] = []
        try:
            if path.exists():
                content = path.read_text(encoding="utf-8")
                entries = json.loads(content).get("entries") or {}
                if entries:
                    lines.append("User preferences and notes:")
                    lines.extend(f"- {key}: {value}" for key, value in entries.items())
        except Exception:
            pass
        # The development checkpoint describes unfinished work from an earlier
        # session. It is only injected while this session is allowed to resume
        # it — otherwise a fresh chat would start by executing the previous
        # session's task.
        if self._task_resume_enabled:
            resume = self.development_supervisor.resume_summary()
            if resume:
                lines.append(resume)
        # Retrieve relevant persistent cross-session memories for this workspace.
        try:
            memories = self.persistent_memory.recent(5)
            if memories:
                lines.append(
                    "Persistent workspace memory:\n"
                    + "\n".join(f"- {m.get('text')}" for m in memories)
                )
        except Exception:
            pass
        combined = "\n\n".join(lines)
        if not combined:
            return None
        if len(combined) > 4000:
            combined = combined[:3997] + "..."
        return combined

    def inject_workspace_memory(self, query: str) -> None:
        """Retrieve top-K relevant persistent memories and inject into context."""
        if self.context_manager is None:
            return
        try:
            memories = self.persistent_memory.search(query, 5)
        except Exception:
            memories = []
        if not memories:
            return
        try:
            current = self._load_memory() or ""
        except Exception:
            current = ""
        # Do not inject a memory the system prompt already carries (for
        # example the recent list) or repeat one within the block.
        seen = {
            line.lstrip("- ").strip().lower()
            for line in current.splitlines()
            if line.strip()
        }
        fresh: list[str] = []
        for memory in memories:
            text = str(memory.get("text") or "").strip()
            if not text or text.lower() in seen:
                continue
            seen.add(text.lower())
            fresh.append(text)
        if not fresh:
            return
        block = "<workspace_memory>\n" + "\n".join(
            f"- {text}" for text in fresh
        ) + "\n</workspace_memory>"
        combined = (current + "\n\n" + block).strip() if current else block
        if len(combined) > 4000:
            combined = combined[:3997] + "..."
        try:
            self.context_manager.set_user_memory(combined)
            self.context_manager.refresh_system_prompt(tools=self.tool_registry.get_tools())
        except Exception:
            pass

    def _refresh_memory_context(self) -> None:
        """Rebuild the system prompt so a memory change reaches the model.

        ``ContextManager.clear`` only drops the conversation; the system prompt
        (and the memory baked into it) survives. This rebuilds it from the
        current memory so stale task state stops being sent to the model.
        """
        if self.context_manager is None:
            return
        self.context_manager.set_user_memory(self._load_memory())
        self.context_manager.refresh_system_prompt(
            tools=self.tool_registry.get_tools()
        )

    def _reset_plan_tool(self) -> None:
        """Drop the in-memory plan so a fresh chat starts without one."""
        plan_tool = self.tool_registry.get("plan") if self.tool_registry else None
        if plan_tool is not None and hasattr(plan_tool, "reset"):
            plan_tool.reset()

    @property
    def task_resume_enabled(self) -> bool:
        """Whether this session may auto-resume the workspace task checkpoint."""
        return self._task_resume_enabled

    def enable_task_resume(self) -> bool:
        """Allow this session to resume the workspace task checkpoint.

        This is the explicit "resume that task" path: it re-activates a task
        that ``reset`` set aside and puts the checkpoint back into the system
        prompt. Returns True when a previously cleared task was re-activated.
        """
        self._task_resume_enabled = True
        restored = self.development_supervisor.restore_active_task()
        self._refresh_memory_context()
        return restored is not None

    async def __aenter__(self) -> "Session":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        warmup = getattr(self, "_warmup_task", None)
        if warmup is not None and not warmup.done():
            warmup.cancel()
            try:
                await warmup
            except (asyncio.CancelledError, Exception):
                pass
        self.cancel_pending_user_inputs("Session closing.")
        self.cancel_pending_mcp_auths("Session closing.")
        self.cancel_pending_plan_reviews("Session closing.")
        try:
            if getattr(self, "tool_registry", None) is not None:
                self.tool_registry.lsp_manager.shutdown()
        except Exception:
            pass
        try:
            if getattr(self, "browser_manager", None) is not None:
                await self.browser_manager.shutdown()
        except Exception:
            pass
        try:
            if getattr(self, "mcp_manager", None) is not None:
                await self.mcp_manager.shutdown()
        except Exception:
            pass
        if getattr(self, "client", None) is not None:
            try:
                await self.client.close()
            except Exception:
                pass

    @property
    def short_id(self) -> str:
        return self.session_id[:8]

    def note_prompt(self, message: str) -> None:
        """The first prompt of a session becomes its title in the session list."""

        if self.title == UNTITLED and message.strip():
            self.title = make_title(message)

    def meta(self) -> SessionMeta:
        usage = (
            self.context_manager.total_usage
            if self.context_manager
            else TokenUsage()
        )
        return SessionMeta(
            session_id=self.session_id,
            cwd=str(self.config.cwd.resolve()),
            model=self.config.model_name,
            title=self.title,
            created_at=self.created_at,
            updated_at=self.updated_at,
            turns=self._turn_count,
            usage={
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
                "cached_tokens": usage.cached_tokens,
                "reasoning_tokens": usage.reasoning_tokens,
            },
        )

    def save_checkpoint(
        self,
        label: str | None = None,
        auto: bool = True,
    ) -> Checkpoint | None:
        """Write the conversation to disk. Never raises: losing a checkpoint
        should not take the turn down with it."""

        supervisor = self.development_supervisor
        if hasattr(supervisor, "_load"):
            supervisor.state = supervisor._load()
        supervisor.checkpoint(
            current_project=self.config.cwd.name,
            project_type=self.project_context.project_type if self.project_context else "unknown",
            workspace_root=str(self.config.cwd.resolve()),
        )

        if not self.config.session.enabled or self.context_manager is None:
            return None

        messages = self.context_manager.export_messages()
        if not messages:
            return None

        signature = (len(messages), hash(messages[-1].get("content") or ""))
        if auto and signature == self._saved_signature:
            return None

        self.updated_at = datetime.now()

        try:
            new_session = not self.store.exists(self.session_id)
            checkpoint = self.store.save(
                self.meta(),
                messages,
                label=label,
                auto=auto,
                max_checkpoints=self.config.session.max_checkpoints,
            )
            if new_session:
                self.store.prune(self.config.session.max_sessions)
        except (OSError, TypeError, ValueError):
            return None

        # Tie the checkpoint to a shadow-git snapshot of the workspace so a
        # later rewind can restore both conversation and file state.
        try:
            commit = self.shadow_git.snapshot(label=checkpoint.label)
            if commit:
                self.shadow_git.map_checkpoint(checkpoint.id, commit)
        except Exception:
            pass

        self._saved_signature = signature
        return checkpoint

    def checkpoints(self) -> list[Checkpoint]:
        meta = self.store.read_meta(self.session_id)
        return meta.checkpoints if meta else []

    def restore(self, record: SessionRecord) -> int:
        """Adopt a saved transcript, identity and all."""

        if self.context_manager is None:
            raise RuntimeError("Session must be initialised before restoring.")

        self.session_id = record.meta.session_id
        self.event_log.switch_session(self.session_id)
        self.title = record.meta.title
        self.created_at = record.meta.created_at
        self.updated_at = record.meta.updated_at
        self._turn_count = record.checkpoint.turn

        restored = self.context_manager.restore_messages(record.messages)
        self.context_manager.set_total_usage(
            TokenUsage(
                prompt_tokens=record.meta.usage.get("prompt_tokens", 0),
                completion_tokens=record.meta.usage.get("completion_tokens", 0),
                total_tokens=record.meta.usage.get("total_tokens", 0),
                cached_tokens=record.meta.usage.get("cached_tokens", 0),
                reasoning_tokens=record.meta.usage.get("reasoning_tokens", 0),
            )
        )

        # A restored transcript is by definition already on disk.
        messages = self.context_manager.export_messages()
        self._saved_signature = (
            (len(messages), hash(messages[-1].get("content") or ""))
            if messages
            else None
        )

        self.loop_detector = LoopDetector()
        self.last_usage = None
        self.turn_usage = TokenUsage()
        self.context_budget_history.clear()
        self.resumed_from = record
        self._reload_session_artifacts()

        return restored

    def _reload_session_artifacts(self) -> None:
        """Load persisted Markdown artifacts for the active `session_id` if present."""
        from tools.core.artifacts import (
            ARTIFACT_FILENAMES,
            ARTIFACT_TITLES,
            artifact_disk_path,
            parse_task_checklist,
            parse_walkthrough_metadata,
        )

        self.artifacts.clear()
        self.active_task_id = None
        self.task_counts = (0, 0)
        for art_type, filename in ARTIFACT_FILENAMES.items():
            path = artifact_disk_path(self.config.cwd, self.session_id, art_type)
            if not path.is_file():
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except OSError:
                continue
            rel_path = f".kryth/artifacts/{self.session_id}/{filename}"
            meta: dict[str, Any] = {
                "artifact_type": art_type,
                "filename": filename,
                "session_id": self.session_id,
                "title": ARTIFACT_TITLES.get(art_type, art_type),
                "summary": "",
                "file_path": str(path),
                "relative_path": rel_path,
                "content": content,
            }
            if art_type == "task":
                items, active_id, active_label = parse_task_checklist(content)
                meta["checklist"] = items
                meta["active_task_id"] = active_id
                meta["active_task_label"] = active_label
                meta["done_count"] = sum(1 for i in items if i["status"] == "completed")
                meta["total_count"] = len(items)
            elif art_type == "walkthrough":
                meta.update(parse_walkthrough_metadata(content))
            self.record_artifact(meta)

    def isolate_fresh_task(
        self,
        reason: str = "New chat: the previous task's continuation state was cleared.",
    ) -> None:
        """Prevent an un-resumed session from adopting a prior workspace task."""
        self._task_resume_enabled = False
        self.development_supervisor.clear_active_task(reason)
        self._reset_plan_tool()
        self._refresh_memory_context()

    def reset(self) -> str:
        """Start over under a new id, leaving whatever was saved on disk."""

        self.cancel_pending_user_inputs("Session reset.")
        self.cancel_pending_mcp_auths("Session reset.")
        self.cancel_pending_plan_reviews("Session reset.")
        # A new conversation must re-earn its own Proceed and authorization.
        manager = getattr(self, "approval_manager", None)
        if manager is not None:
            manager.plan_approved = False
            manager.cancel_all_tasks()
        self.current_authorization_id = None
        self.artifacts.clear()
        self.active_task_id = None
        self.task_counts = (0, 0)
        self.session_id = str(uuid.uuid4())
        self.created_at = datetime.now()
        self.updated_at = self.created_at
        self.title = UNTITLED
        self.resumed_from = None
        self._turn_count = 0
        self._saved_signature = None
        self.last_usage = None
        self.turn_usage = TokenUsage()
        self.context_budget_history.clear()
        self.loop_detector = LoopDetector()

        if self.context_manager is not None:
            self.context_manager.clear()
            self.context_manager.set_total_usage(TokenUsage())

        # A new conversation must not inherit the previous session's unfinished
        # task. Drop the task/plan continuation state and keep it out of the
        # system prompt, so the next turn starts from the user's message
        # instead of resuming work they never asked for.
        self.isolate_fresh_task(
            "New chat: the previous task's continuation state was cleared."
        )

        return self.session_id

    def resume(
        self,
        session_id: str,
        checkpoint_id: str | None = None,
    ) -> SessionRecord | None:
        """Load a session by id or prefix and continue it. None if unknown."""

        resolved = self.store.resolve(session_id, self.config.cwd)
        if resolved is None:
            return None

        record = self.store.load(resolved, checkpoint_id)
        if record is None:
            return None

        self.restore(record)
        # Restoring a saved conversation is an explicit request to pick the
        # work back up, so the workspace checkpoint becomes resumable again.
        self.enable_task_resume()
        return record

    def reset_turn_usage(self) -> None:
        self.turn_usage = TokenUsage()
    
    def inc_turn(self) -> int:
        """Count one user turn. A turn may span many model round-trips."""
        self._turn_count += 1
        self.updated_at = datetime.now()

        return self._turn_count

    @property
    def turns(self) -> int:
        return self._turn_count
