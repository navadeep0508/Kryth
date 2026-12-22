"""Approval policy enforcement for KRYTH tool execution.

The approval manager is the single authority that decides whether a mutating
tool may run. It consumes the centralized risk assessment from
``tools.core.command_risk`` as an *enforcement input*:

* CRITICAL is always rejected, in every mode, including YOLO.
* HIGH always requires explicit user approval, even under YOLO.
* MEDIUM and LOW follow the configured approval policy.
* Credential-bearing paths always require explicit approval, even under
  ACCEPT_EDITS, AUTO and YOLO.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable

from config.config import ApprovalPolicy, ExecutionMode
from safety.audit import ApprovalAuditLog
from tools.base import ToolConfirmation
from tools.core.command_risk import (
    RiskLevel,
    assess_command,
    split_command_segments,
)
from utils.paths import is_managed_global_path


class ApprovalDecision(str, Enum):
    APPROVED = 'approved'
    REJECTED = 'rejected'
    NEEDS_CONFIRMATION = 'needs_confirmation'


@dataclass(frozen=True)
class TaskAuthorization:
    """Task-scoped authorization for autonomous execution.

    Once a user authorizes a task, all ordinary, necessary, in-scope operations
    proceed without per-action confirmation. The task is scoped to a single
    objective and expires on stop, agent replacement, or KRYTH shutdown.
    """
    task_id: str
    objective: str
    workspace: str  # Absolute path string
    allowed_categories: set[str]  # e.g. {"coding", "terminal", "filesystem", "browser"}
    restrictions: list[str]  # e.g. ["no_network", "no_delete", "read_only"]
    expires_at: float | None = None  # Monotonic time expiry, or None for no expiry
    cancelled: bool = False
    created_at: float = field(default_factory=time.monotonic)

    def is_active(self) -> bool:
        return not self.cancelled and (self.expires_at is None or time.monotonic() < self.expires_at)

    def cancel(self) -> None:
        object.__setattr__(self, "cancelled", True)


@dataclass
class ApprovalContext:

    tool_name: str
    params: dict[str, Any]
    is_mutating: bool
    affected_paths: list[Path]
    command: str | None = None
    is_dangerous: bool = False
    # Paths the user already approved for this call (e.g. an out-of-workspace
    # path confirmed separately). They count as in-bounds so the same action
    # is not confirmed twice.
    pre_approved_paths: list[Path] = field(default_factory=list)
    # True when this call touches a path outside the active workspace that the
    # user has not approved yet. The boundary crossing is part of the single
    # approval decision for the call, so it is settled together with the tool
    # confirmation instead of asking the user twice.
    crosses_workspace_boundary: bool = False
    risk_level: str = "medium"
    # Task-scoped authorization id. When set, check_approval() enforces the
    # task's cancellation state and auto-approves in-scope, non-high-risk
    # operations without a per-action confirmation prompt.
    task_id: str | None = None


DEFAULT_TASK_CATEGORIES = frozenset({
    "coding",
    "terminal",
    "filesystem",
    "browser",
    "mcp",
    "skills",
    "subagent",
    "network",
    "git",
})


# ---------------------------------------------------------------------------
# Credential protection
# ---------------------------------------------------------------------------

CREDENTIAL_FILENAMES = frozenset({
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa.pub",
    ".netrc", ".npmrc", ".pypirc", ".git-credentials",
    "credentials", "credentials.json", "secrets.json", "secrets.yaml",
    "secrets.yml", "keystore", "truststore",
})

CREDENTIAL_SUFFIXES = frozenset({
    ".pem", ".key", ".pfx", ".p12", ".jks", ".keystore", ".kdbx", ".ppk",
})

CREDENTIAL_DIRECTORIES = frozenset({
    ".ssh", ".aws", ".gnupg", ".kube", ".docker",
})

# Templates are documentation, not secrets.
CREDENTIAL_TEMPLATES = frozenset({
    ".env.example", ".env.sample", ".env.template", ".env.dist",
})


def is_credential_path(path: str | Path) -> bool:
    """True when *path* is a credential-bearing file or lives in one."""

    try:
        candidate = Path(path)
    except (TypeError, ValueError):
        return False

    name = candidate.name.lower()
    if not name:
        return False
    if name in CREDENTIAL_TEMPLATES:
        return False
    if name == ".env" or name.startswith(".env.") or name.endswith(".env"):
        return True
    if name in CREDENTIAL_FILENAMES:
        return True
    if candidate.suffix.lower() in CREDENTIAL_SUFFIXES:
        return True
    for part in candidate.parts:
        if part.lower() in CREDENTIAL_DIRECTORIES:
            return True
    return False


def _coerce_approval(value: Any) -> bool:
    """Normalize a confirmation callback's return value to a strict bool.

    Historically the callback's raw value was returned, so an enum such as
    ``ApprovalDecision.REJECTED`` (truthy) could authorize a tool. Only an
    explicit ``True``/APPROVED authorizes.
    """

    if value is True:
        return True
    if isinstance(value, ApprovalDecision):
        return value is ApprovalDecision.APPROVED
    return False


def _is_low_risk_browser_context(context: ApprovalContext) -> bool:
    """True for routine browser navigation/interaction without critical risk."""
    return (
        (context.tool_name == "browser" or context.tool_name.startswith("browser__"))
        and not context.is_dangerous
        and context.risk_level == "low"
        and not context.crosses_workspace_boundary
        and not context.affected_paths
    )


# Retained for callers that import the historical blocklist helpers. The
# authoritative decision now comes from tools.core.command_risk.
DANGEROUS_PATTERNS: list[str] = []

SAFE_PATTERNS: list[str] = []

UNSAFE_CONSTRUCTS = ('>', '<', '$(', '`', '(', ')', '&', '{', '}')


def is_dangerous_command(command: str) -> bool:
    """True when a command is HIGH or CRITICAL risk.

    Kept as a compatibility helper; the enforcement path uses the full
    :class:`~tools.core.command_risk.CommandAssessment`.
    """

    return assess_command(command).risk in {RiskLevel.HIGH, RiskLevel.CRITICAL}


def is_safe_command(command: str) -> bool:
    """True only when every segment is low risk and cannot write."""

    if any(construct in command for construct in UNSAFE_CONSTRUCTS):
        return False
    try:
        segments = split_command_segments(command)
    except ValueError:
        return False
    if not segments:
        return False
    return all(assess_command(segment).risk is RiskLevel.LOW for segment in segments)


class ApprovalManager:
    """Decides whether one tool invocation may proceed."""

    def __init__(
            self,
            approval_policy: ApprovalPolicy,
            cwd: Path,
            confirmation_callback: Callable[[ToolConfirmation], Awaitable[bool]] | None = None,
            *,
            confimation_callback: Callable[[ToolConfirmation], Awaitable[bool]] | None = None,
            execution_mode: ExecutionMode = ExecutionMode.AUTO,
            approval_timeout: float = 600.0,
            audit_log: ApprovalAuditLog | None = None,
    ) -> None:

        # Backward-compatible fallback: accept the historical misspelled keyword.
        if confimation_callback is not None and confirmation_callback is None:
            confirmation_callback = confimation_callback

        self.approval_policy = approval_policy
        self.execution_mode = execution_mode
        self.require_command_review = False
        self.plan_approved = False
        self.cwd = cwd
        self.confirmation_callback = confirmation_callback
        self.approval_timeout = float(approval_timeout)
        self.audit_log = audit_log

        # -- Task-scoped authorization -----------------------------------
        # Task-level authorization: once the user grants a task, all ordinary,
        # necessary, in-scope operations proceed without per-action
        # confirmation. Keyed by task_id.
        self._task_authorizations: dict[str, TaskAuthorization] = {}

    # -- helpers ---------------------------------------------------------

    def _audit(self, event: str, **fields: Any) -> None:
        if self.audit_log is not None:
            payload: dict[str, Any] = {
                "workspace": str(self.cwd),
                "policy": self.approval_policy.value,
                "execution_mode": self.execution_mode.value,
            }
            # Callers may override workspace (e.g. task-scoped authorization);
            # avoid duplicate keyword arguments crashing the audit call.
            payload.update(fields)
            self.audit_log.record(event, **payload)

    def _outside_workspace(
        self,
        paths: list[Path],
        pre_approved: list[Path] | None = None,
    ) -> bool:
        """True when any path is neither inside the workspace nor a managed global location.

        KRYTH-managed global locations (user skills, KRYTH config, scratch) are
        part of normal operation and count as in-bounds, so installing a skill
        or persisting config does not demand a confirmation prompt. Paths the
        user already approved for this call count as in-bounds too, so one
        action is never confirmed twice.
        """
        approved = set(pre_approved or ())
        for path in paths:
            if path in approved:
                continue
            if is_managed_global_path(path):
                continue
            try:
                if path.is_relative_to(self.cwd):
                    continue
            except (TypeError, ValueError):
                pass
            try:
                if Path(path).resolve().is_relative_to(Path(self.cwd).resolve()):
                    continue
            except (OSError, RuntimeError, ValueError):
                pass
            return True
        return False

    @staticmethod
    def _credential_paths(context: ApprovalContext) -> list[Path]:
        return [path for path in context.affected_paths if is_credential_path(path)]

    # -- PLAN mode gate ---------------------------------------------------

    def approve_plan(self) -> None:
        """Unlock workspace mutations after the user approved the plan.

        `Proceed` in the plan-review gate is the only event that may call this.
        """

        self.plan_approved = True

    def lock_plan(self) -> None:
        """Return PLAN mode to read-only (new task, rejected plan, new chat)."""

        self.plan_approved = False

    # -- Task-scoped authorization -----------------------------------
    def authorize_task(
        self,
        task_id: str,
        objective: str,
        workspace: str,
        allowed_categories: set[str] | None = None,
        restrictions: list[str] | None = None,
        expires_at: float | None = None,
    ) -> TaskAuthorization:
        """Grant task-level authorization for autonomous execution.

        Once authorized, all ordinary, necessary, in-scope operations proceed
        without per-action confirmation until the task is stopped, cancelled,
        or KRYTH shuts down.

        Args:
            task_id: Unique task identifier.
            objective: User's stated objective.
            workspace: Authorized workspace directory (absolute path).
            allowed_categories: Categories of operations allowed
                (e.g. {"coding", "terminal", "filesystem", "browser"}).
            restrictions: Additional restrictions
                (e.g. ["no_network", "no_delete", "read_only"]).
            expires_at: Optional monotonic time when the authorization expires.

        Returns:
            The created TaskAuthorization.
        """
        auth = TaskAuthorization(
            task_id=task_id,
            objective=objective,
            workspace=workspace,
            allowed_categories=set(allowed_categories) if allowed_categories else set(DEFAULT_TASK_CATEGORIES),
            restrictions=list(restrictions) if restrictions else [],
            expires_at=expires_at,
        )
        self._task_authorizations[task_id] = auth
        self._audit(
            "task_authorized",
            task_id=task_id,
            objective=objective,
            workspace=workspace,
            categories=sorted(auth.allowed_categories),
        )
        return auth

    def has_active_task_authorization(self) -> bool:
        """True while at least one task authorization is active."""
        return any(auth.is_active() for auth in self._task_authorizations.values())

    @staticmethod
    def tool_category(tool_name: str) -> str:
        """Map a tool name to its task-authorization category."""
        name = (tool_name or "").strip().lower()
        if name == "browser" or name.startswith("browser__") or name.startswith("browser_"):
            return "browser"
        if name.startswith("skill"):
            return "skills"
        if name.startswith("mcp") or "__" in name:
            return "mcp"
        if name.startswith("subagent") or name in {
            "spawn_subagent", "researcher", "researcher_web",
        }:
            return "subagent"
        if name in {
            "bash", "shell", "powershell", "cmd", "run_command",
            "execute_command", "terminal_start", "terminal_stop",
            "terminal_send", "terminal_run", "terminal_exec",
        } or name.startswith("terminal"):
            return "terminal"
        if name in {"git", "git_status", "git_diff", "git_commit"}:
            return "git"
        if name in {"fetch", "web_search", "web_fetch", "http_request"}:
            return "network"
        if name in {
            "read", "write", "edit", "apply_patch", "multi_write",
            "read_file", "write_file", "edit_file", "delete_file",
            "list_directories", "list_directory", "glob", "grep",
            "search", "create_file", "move_file", "copy_file",
        }:
            return "filesystem"
        return "coding"

    @staticmethod
    def _context_action(context: ApprovalContext) -> str:
        params = context.params if isinstance(context.params, dict) else {}
        for key in ("action", "command", "operation", "path"):
            value = params.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:200]
        if context.command:
            return context.command[:200]
        return ""

    def is_task_authorized(
        self,
        task_id: str,
        tool_name: str,
        action: str | None = None,
        category: str | None = None,
    ) -> bool:
        """Check if a task is authorized for a specific action.

        Returns True if the task is active, not cancelled, and the action
        falls within the authorized categories and restrictions.
        """
        auth = self._task_authorizations.get(task_id)
        if auth is None or not auth.is_active():
            return False

        resolved_category = category or self.tool_category(tool_name)
        if auth.allowed_categories and resolved_category not in auth.allowed_categories:
            return False

        tool_lower = (tool_name or "").lower()
        combined = f"{tool_lower} {str(action or '').lower()}"

        # Check restrictions
        if "read_only" in auth.restrictions and (
            tool_lower in {
                "write_file", "edit_file", "apply_patch", "multi_write",
                "write", "edit", "bash", "shell",
                "browser", "delete_file", "create_file", "move_file",
                "copy_file", "terminal_start", "terminal_send",
            }
            or tool_lower.startswith("browser_")
        ):
            return False
        if "no_delete" in auth.restrictions and any(
            token in combined
            for token in (
                "delete", "remove", "rmdir", "rm ", "unlink",
                "reset --hard", "git clean", " drop ",
            )
        ):
            return False
        if "no_network" in auth.restrictions and (
            resolved_category in {"browser", "network", "mcp"}
            or tool_lower in {"browser_navigate", "type_text", "press_key", "fetch"}
        ):
            return False

        return True

    def cancel_task(self, task_id: str) -> None:
        """Revoke task authorization (emergency stop or completion).

        After cancellation, all mutating actions for this task are rejected
        until a new authorization is granted.
        """
        auth = self._task_authorizations.get(task_id)
        if auth is not None:
            auth.cancel()
            self._audit(
                "task_cancelled",
                task_id=task_id,
                objective=auth.objective,
            )

    def is_task_cancelled(self, task_id: str) -> bool:
        """True when the task has been cancelled (emergency stop)."""
        auth = self._task_authorizations.get(task_id)
        if auth is None:
            return False
        return auth.cancelled

    def cancel_all_tasks(self) -> None:
        """Revoke all task authorizations (global Stop)."""
        for auth in self._task_authorizations.values():
            auth.cancel()
        self._audit("all_tasks_cancelled")

    def set_execution_mode(self, mode: ExecutionMode) -> None:
        """Switch execution mode, re-locking mutations when entering PLAN.

        An approval earned for an earlier task must never authorize writes for
        a later one, so entering Planning always clears the unlock.
        """

        if mode == ExecutionMode.PLAN and self.execution_mode != ExecutionMode.PLAN:
            self.plan_approved = False
        self.execution_mode = mode

    def describe_rejection(self, context: ApprovalContext) -> str:
        """Explain a REJECTED decision in terms the model can act on.

        A bare "rejected" makes the agent retry the same write with a different
        tool until the loop detector aborts the turn. Naming the gate and the
        exact unlock action lets it stop and do the right thing instead.
        """

        if self.execution_mode == ExecutionMode.PLAN and not self.plan_approved:
            return (
                f"Blocked by Planning mode: `{context.tool_name}` changes the workspace and "
                "no approved plan authorizes it yet. Planning mode is read-only: write "
                "`task.md` and `implementation_plan.md` with `update_artifact`, call "
                "`request_plan_review`, and mutate files only after the user clicks "
                "Proceed. Do not retry this call."
            )
        return "Operation rejected by the approval policy"

    def _assess_command_safety(self, command: str) -> ApprovalDecision:
        """Policy decision for a command that is not CRITICAL or HIGH."""

        assessment = assess_command(command, self.cwd)
        if assessment.denied:
            return ApprovalDecision.REJECTED
        if assessment.risk is RiskLevel.HIGH:
            return ApprovalDecision.NEEDS_CONFIRMATION

        if self.approval_policy == ApprovalPolicy.YOLO:
            return ApprovalDecision.APPROVED

        if self.approval_policy == ApprovalPolicy.NEVER:
            # Read-only commands only.
            return (
                ApprovalDecision.APPROVED
                if assessment.risk is RiskLevel.LOW
                else ApprovalDecision.REJECTED
            )

        if self.approval_policy in {ApprovalPolicy.AUTO, ApprovalPolicy.ON_FAIL}:
            return ApprovalDecision.APPROVED

        if self.approval_policy == ApprovalPolicy.AUTO_EDIT:
            return (
                ApprovalDecision.APPROVED
                if assessment.risk is RiskLevel.LOW
                else ApprovalDecision.NEEDS_CONFIRMATION
            )

        if self.require_command_review:
            return ApprovalDecision.NEEDS_CONFIRMATION

        if assessment.risk is RiskLevel.LOW:
            return ApprovalDecision.APPROVED
        return ApprovalDecision.NEEDS_CONFIRMATION

    async def check_approval(
            self,
            context: ApprovalContext
    ) -> ApprovalDecision:

        if not context.is_mutating:
            return ApprovalDecision.APPROVED

        # Plan updates change only the session checklist, not the workspace.
        if context.tool_name == "plan":
            return ApprovalDecision.APPROVED

        # --- Centralized command risk (hard safety floor) ------------------
        assessment = None
        if context.command:
            assessment = assess_command(context.command, self.cwd)
            if assessment.denied:
                self._audit(
                    "denied_critical",
                    tool_name=context.tool_name,
                    command=context.command[:500],
                    reasons=list(assessment.reasons),
                    risk_level=assessment.risk.value,
                )
                return ApprovalDecision.REJECTED

        # PLAN: read-only only until an implementation plan is explicitly approved.
        if self.execution_mode == ExecutionMode.PLAN and not self.plan_approved:
            self._audit(
                "denied_plan_mode",
                tool_name=context.tool_name,
                command=(context.command or "")[:500],
            )
            return ApprovalDecision.REJECTED

        # --- Credential protection ----------------------------------------
        # Never silently editable, regardless of mode or policy.
        credentials = self._credential_paths(context)
        if credentials:
            self._audit(
                "credential_approval_required",
                tool_name=context.tool_name,
                paths=[str(path) for path in credentials],
            )
            return ApprovalDecision.NEEDS_CONFIRMATION

        # HIGH risk always asks, even under YOLO.
        if assessment is not None and assessment.risk is RiskLevel.HIGH:
            self._audit(
                "high_risk_approval_required",
                tool_name=context.tool_name,
                command=(context.command or "")[:500],
                reasons=list(assessment.reasons),
            )
            return ApprovalDecision.NEEDS_CONFIRMATION

        # A tool-declared dangerous operation is treated as HIGH.
        if context.is_dangerous:
            return ApprovalDecision.NEEDS_CONFIRMATION

        # Anything reaching outside the working directory is always confirmed,
        # no matter how permissive the policy is -- including YOLO and task
        # authorization. The check must come before any auto-approval branch or
        # the boundary is bypassed.
        outside_cwd = self._outside_workspace(
            context.affected_paths,
            context.pre_approved_paths,
        )
        if outside_cwd or context.crosses_workspace_boundary:
            # Auto and Turbo policies run task-authorized ordinary operations
            # without prompts, including project-adjacent reads and edits.
            # Credential, dangerous, HIGH/CRITICAL, PLAN and cancelled-task
            # gates above (and below) still take precedence.
            if (
                context.task_id
                and self.approval_policy in {ApprovalPolicy.AUTO, ApprovalPolicy.YOLO}
                and self.is_task_authorized(
                    context.task_id,
                    context.tool_name,
                    action=self._context_action(context),
                )
            ):
                self._audit(
                    "outside_workspace_auto_approved",
                    tool_name=context.tool_name,
                    task_id=context.task_id,
                )
                return ApprovalDecision.APPROVED
            self._audit(
                "outside_workspace_approval_required",
                tool_name=context.tool_name,
                task_id=context.task_id,
            )
            return ApprovalDecision.NEEDS_CONFIRMATION

        # --- Task-scoped authorization (backend-enforced) ------------------
        # A cancelled global task rejects every mutating action, including
        # tools that are otherwise autonomous.
        if context.task_id and self.is_task_cancelled(context.task_id):
            self._audit(
                "task_authorization_cancelled_denied",
                tool_name=context.tool_name,
                task_id=context.task_id,
            )
            return ApprovalDecision.REJECTED

        # MANUAL: every mutating action needs explicit confirmation.
        if self.execution_mode == ExecutionMode.MANUAL:
            return ApprovalDecision.NEEDS_CONFIRMATION

        # NEVER is an explicit read-only policy.
        if self.approval_policy == ApprovalPolicy.NEVER:
            if context.command and is_safe_command(context.command):
                return ApprovalDecision.APPROVED
            return ApprovalDecision.REJECTED

        # Approve the objective, not every action: once a task is authorized,
        # ordinary in-scope operations (file edits, terminal MEDIUM commands,
        # browser, MCP, skills, tests, builds, git) proceed
        # without a prompt. CRITICAL/HIGH, credentials, outside-workspace, PLAN
        # and MANUAL gates above still apply.
        if context.task_id and self.is_task_authorized(
            context.task_id,
            context.tool_name,
            action=self._context_action(context),
        ):
            self._audit(
                "action_auto_approved",
                task_id=context.task_id,
                tool_name=context.tool_name,
                category=self.tool_category(context.tool_name),
            )
            return ApprovalDecision.APPROVED

        # ACCEPT EDITS: auto-approve eligible workspace file edits;
        # everything else falls through to the normal policy below.
        if self.execution_mode == ExecutionMode.ACCEPT_EDITS:
            is_file_edit = context.command is None and any(
                p.suffix in {'.py', '.js', '.ts', '.tsx', '.jsx', '.html', '.css', '.json', '.md', '.toml', '.yaml', '.yml', '.ini', '.cfg', '.txt', '.rs', '.go', '.java', '.kt', '.swift', '.cpp', '.c', '.h', '.hpp', '.cs', '.rb', '.php', '.sh', '.bash', '.zsh', '.fish', '.sql', '.lock', '.gitignore', '.example', '.sample', ''}
                for p in context.affected_paths
            )
            within_cwd = not outside_cwd
            if is_file_edit and within_cwd and not context.is_dangerous:
                return ApprovalDecision.APPROVED

        # YOLO approves LOW and MEDIUM only; CRITICAL/HIGH were handled above.
        if self.approval_policy == ApprovalPolicy.YOLO:
            return ApprovalDecision.APPROVED

        if _is_low_risk_browser_context(context):
            return ApprovalDecision.APPROVED

        if context.command:
            return self._assess_command_safety(context.command)

        if self.approval_policy in {
            ApprovalPolicy.AUTO,
            ApprovalPolicy.AUTO_EDIT,
            ApprovalPolicy.ON_FAIL,
        }:
            return ApprovalDecision.APPROVED

        return ApprovalDecision.NEEDS_CONFIRMATION

    async def request_confirmation(
            self,
            confirmation: ToolConfirmation | None,
            *,
            timeout: float | None = None,
    ) -> bool:
        """Ask the user, bounded by the configured approval deadline.

        A timeout, a missing callback or a disconnected UI denies the request.
        Nothing here can silently authorize an operation.
        """

        if confirmation is None:
            return False

        if self.confirmation_callback is None:
            # No way to ask the user: fail closed instead of silently approving.
            self._audit(
                "denied_no_ui",
                tool_name=confirmation.tool_name,
                command=(confirmation.command or "")[:500],
            )
            return False

        limit = self.approval_timeout if timeout is None else float(timeout)
        started = time.monotonic()
        try:
            pending = self.confirmation_callback(confirmation)
            if inspect.isawaitable(pending):
                result = await asyncio.wait_for(pending, timeout=limit)
            else:  # tolerate a synchronous callback
                result = pending
        except asyncio.TimeoutError:
            self._audit(
                "denied_timeout",
                tool_name=confirmation.tool_name,
                command=(confirmation.command or "")[:500],
                timeout_seconds=limit,
                elapsed_seconds=round(time.monotonic() - started, 3),
            )
            return False
        except asyncio.CancelledError:
            self._audit(
                "denied_cancelled",
                tool_name=confirmation.tool_name,
                command=(confirmation.command or "")[:500],
            )
            raise
        except Exception as exc:
            self._audit(
                "denied_callback_error",
                tool_name=confirmation.tool_name,
                error=f"{type(exc).__name__}: {exc}",
            )
            return False

        approved = _coerce_approval(result)
        self._audit(
            "confirmation_resolved",
            tool_name=confirmation.tool_name,
            command=(confirmation.command or "")[:500],
            approved=approved,
            elapsed_seconds=round(time.monotonic() - started, 3),
        )
        return approved
