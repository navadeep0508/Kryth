"""Persistent browser task state machine for KRYTH Browser 3.0.

This module implements the lifecycle, checkpointing, pause/resume and
human-in-the-loop state transitions described in the KRYTH Browser 3.0
specification (Parts 10, 11, 16). It is a *pure data/service layer* and
does not drive the browser directly; the agent runtime owns transitions
by calling into :class:`BrowserTask` / :class:`BrowserTaskManager`.

Design goals
------------
* Explicit, exhaustive state machine with validated transitions.
* JSON-serialisable checkpoints that never persist secrets, OTP codes,
  passwords or authentication tokens.
* Safe resume: already-completed consequential actions are not repeated.
* Integration-friendly: no dependency on the browser dispatcher or the
  approval system; both can be injected by callers.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable

# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------


class BrowserTaskState(str, Enum):
    """Lifecycle states for an autonomous browser task."""

    CREATED = "created"
    RUNNING = "running"
    AUTHENTICATION_REQUIRED = "authentication_required"
    OTP_REQUIRED = "otp_required"
    CAPTCHA_REQUIRED = "captcha_required"
    APPROVAL_REQUIRED = "approval_required"
    WAITING_FOR_USER = "waiting_for_user"
    VERIFYING = "verifying"
    RECOVERING = "recovering"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Terminal states cannot transition out.
_TERMINAL_STATES: frozenset[BrowserTaskState] = frozenset(
    {BrowserTaskState.COMPLETED, BrowserTaskState.FAILED, BrowserTaskState.CANCELLED}
)

# Allowed transitions. Any transition not listed here is rejected.
_ALLOWED_TRANSITIONS: dict[BrowserTaskState, frozenset[BrowserTaskState]] = {
    BrowserTaskState.CREATED: frozenset(
        {BrowserTaskState.RUNNING, BrowserTaskState.CANCELLED, BrowserTaskState.FAILED}
    ),
    BrowserTaskState.RUNNING: frozenset(
        {
            BrowserTaskState.AUTHENTICATION_REQUIRED,
            BrowserTaskState.OTP_REQUIRED,
            BrowserTaskState.CAPTCHA_REQUIRED,
            BrowserTaskState.APPROVAL_REQUIRED,
            BrowserTaskState.VERIFYING,
            BrowserTaskState.RECOVERING,
            BrowserTaskState.PAUSED,
            BrowserTaskState.COMPLETED,
            BrowserTaskState.FAILED,
            BrowserTaskState.CANCELLED,
        }
    ),
    BrowserTaskState.AUTHENTICATION_REQUIRED: frozenset(
        {BrowserTaskState.WAITING_FOR_USER, BrowserTaskState.RUNNING, BrowserTaskState.FAILED, BrowserTaskState.CANCELLED}
    ),
    BrowserTaskState.OTP_REQUIRED: frozenset(
        {BrowserTaskState.WAITING_FOR_USER, BrowserTaskState.RUNNING, BrowserTaskState.FAILED, BrowserTaskState.CANCELLED}
    ),
    BrowserTaskState.CAPTCHA_REQUIRED: frozenset(
        {BrowserTaskState.WAITING_FOR_USER, BrowserTaskState.RUNNING, BrowserTaskState.FAILED, BrowserTaskState.CANCELLED}
    ),
    BrowserTaskState.APPROVAL_REQUIRED: frozenset(
        {BrowserTaskState.WAITING_FOR_USER, BrowserTaskState.RUNNING, BrowserTaskState.FAILED, BrowserTaskState.CANCELLED}
    ),
    BrowserTaskState.WAITING_FOR_USER: frozenset(
        {
            BrowserTaskState.RUNNING,
            BrowserTaskState.VERIFYING,
            BrowserTaskState.RECOVERING,
            BrowserTaskState.PAUSED,
            BrowserTaskState.FAILED,
            BrowserTaskState.CANCELLED,
        }
    ),
    BrowserTaskState.VERIFYING: frozenset(
        {
            BrowserTaskState.RUNNING,
            BrowserTaskState.RECOVERING,
            BrowserTaskState.COMPLETED,
            BrowserTaskState.FAILED,
            BrowserTaskState.CANCELLED,
        }
    ),
    BrowserTaskState.RECOVERING: frozenset(
        {
            BrowserTaskState.RUNNING,
            BrowserTaskState.WAITING_FOR_USER,
            BrowserTaskState.PAUSED,
            BrowserTaskState.FAILED,
            BrowserTaskState.CANCELLED,
        }
    ),
    BrowserTaskState.PAUSED: frozenset(
        {
            BrowserTaskState.RUNNING,
            BrowserTaskState.RECOVERING,
            BrowserTaskState.CANCELLED,
            BrowserTaskState.FAILED,
        }
    ),
    BrowserTaskState.COMPLETED: frozenset(),
    BrowserTaskState.FAILED: frozenset({BrowserTaskState.RECOVERING, BrowserTaskState.CANCELLED}),
    BrowserTaskState.CANCELLED: frozenset(),
}


class InvalidTransitionError(ValueError):
    """Raised when a state transition is not permitted."""


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

# Fields that must never be persisted in a checkpoint.
_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "otp",
        "otp_code",
        "code",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "apikey",
        "bearer",
    }
)


def _scrub_secrets(obj: Any) -> Any:
    """Recursively remove secret-like keys from a checkpoint payload."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).lower() in _SECRET_KEYS or str(k).lower().endswith("_secret"):
                continue
            out[k] = _scrub_secrets(v)
        return out
    if isinstance(obj, list):
        return [_scrub_secrets(x) for x in obj]
    if isinstance(obj, tuple):
        return [_scrub_secrets(x) for x in obj]
    return obj


@dataclass
class BrowserTaskStep:
    """A recorded step inside a browser task."""

    index: int
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    succeeded: bool = False
    skipped: bool = False
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _scrub_secrets(asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BrowserTaskStep":
        return cls(
            index=int(data.get("index", 0)),
            action=str(data.get("action", "")),
            params=dict(data.get("params") or {}),
            result=data.get("result"),
            succeeded=bool(data.get("succeeded", False)),
            skipped=bool(data.get("skipped", False)),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
            error=data.get("error"),
        )


@dataclass
class BrowserTask:
    """A single autonomous browser task with full lifecycle tracking."""

    task_id: str
    goal: str
    state: BrowserTaskState = BrowserTaskState.CREATED
    backend: str | None = None  # "internal" | "external"
    active_tab_id: str | None = None
    current_url: str | None = None
    page_title: str | None = None
    completed_steps: list[BrowserTaskStep] = field(default_factory=list)
    pending_steps: list[str] = field(default_factory=list)
    last_successful_action: str | None = None
    current_observation: dict[str, Any] | None = None
    pending_permission: dict[str, Any] | None = None
    authentication_state: str | None = None
    task_data: dict[str, Any] = field(default_factory=dict)
    retry_info: dict[str, Any] = field(default_factory=dict)
    checkpoint: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    # Consequential actions already executed; never repeat on resume.
    executed_action_keys: set[str] = field(default_factory=set)
    error: str | None = None
    cancel_reason: str | None = None

    # ------------------------------------------------------------------ state
    def transition(self, new_state: BrowserTaskState, *, reason: str | None = None) -> None:
        """Validate and apply a state transition."""
        if self.state in _TERMINAL_STATES and new_state != self.state:
            # Terminal states may only be re-entered by recovery from FAILED.
            if not (self.state is BrowserTaskState.FAILED and new_state is BrowserTaskState.RECOVERING):
                raise InvalidTransitionError(
                    f"Cannot transition from terminal state {self.state.value} to {new_state.value}."
                )
        allowed = _ALLOWED_TRANSITIONS.get(self.state, frozenset())
        if new_state not in allowed and new_state != self.state:
            raise InvalidTransitionError(
                f"Transition {self.state.value} -> {new_state.value} is not permitted."
            )
        self.state = new_state
        self.updated_at = time.time()
        if reason and new_state in {BrowserTaskState.FAILED, BrowserTaskState.CANCELLED}:
            if new_state is BrowserTaskState.FAILED:
                self.error = reason
            else:
                self.cancel_reason = reason

    def is_terminal(self) -> bool:
        return self.state in _TERMINAL_STATES

    # --------------------------------------------------------------- execution
    def record_step(self, step: BrowserTaskStep) -> None:
        self.completed_steps.append(step)
        if step.succeeded and step.action:
            self.last_successful_action = step.action
            key = f"{step.action}:{json.dumps(step.params, sort_keys=True, default=str)}"
            self.executed_action_keys.add(key)
        self.updated_at = time.time()

    def has_executed(self, action: str, params: dict[str, Any] | None = None) -> bool:
        """Return True if a consequential action was already performed."""
        key = f"{action}:{json.dumps(params or {}, sort_keys=True, default=str)}"
        return key in self.executed_action_keys

    def mark_paused(self, reason: str | None = None) -> None:
        if self.state not in _TERMINAL_STATES:
            self.transition(BrowserTaskState.PAUSED, reason=reason)

    def mark_completed(self) -> None:
        self.transition(BrowserTaskState.COMPLETED)

    def mark_failed(self, reason: str) -> None:
        self.transition(BrowserTaskState.FAILED, reason=reason)

    def mark_cancelled(self, reason: str | None = None) -> None:
        self.transition(BrowserTaskState.CANCELLED, reason=reason or "cancelled by user")

    # --------------------------------------------------------------- checkpoint
    def build_checkpoint(self) -> dict[str, Any]:
        """Build a secret-free checkpoint payload."""
        payload = {
            "task_id": self.task_id,
            "goal": self.goal,
            "state": self.state.value,
            "backend": self.backend,
            "active_tab_id": self.active_tab_id,
            "current_url": self.current_url,
            "page_title": self.page_title,
            "completed_steps": [s.to_dict() for s in self.completed_steps],
            "pending_steps": list(self.pending_steps),
            "last_successful_action": self.last_successful_action,
            "current_observation": _scrub_secrets(self.current_observation),
            "pending_permission": _scrub_secrets(self.pending_permission),
            "authentication_state": self.authentication_state,
            "task_data": _scrub_secrets(self.task_data),
            "retry_info": _scrub_secrets(self.retry_info),
            "executed_action_keys": sorted(self.executed_action_keys),
            "error": self.error,
            "cancel_reason": self.cancel_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        self.checkpoint = _scrub_secrets(payload)
        return self.checkpoint

    def apply_checkpoint(self, data: dict[str, Any]) -> None:
        """Restore task state from a checkpoint (secrets are never restored)."""
        self.task_id = str(data.get("task_id", self.task_id))
        self.goal = str(data.get("goal", self.goal))
        try:
            self.state = BrowserTaskState(str(data.get("state", self.state.value)))
        except ValueError:
            self.state = self.state
        self.backend = data.get("backend", self.backend)
        self.active_tab_id = data.get("active_tab_id", self.active_tab_id)
        self.current_url = data.get("current_url", self.current_url)
        self.page_title = data.get("page_title", self.page_title)
        self.completed_steps = [
            BrowserTaskStep.from_dict(x) for x in (data.get("completed_steps") or [])
        ]
        self.pending_steps = list(data.get("pending_steps") or [])
        self.last_successful_action = data.get("last_successful_action", self.last_successful_action)
        self.current_observation = data.get("current_observation", self.current_observation)
        self.pending_permission = data.get("pending_permission", self.pending_permission)
        self.authentication_state = data.get("authentication_state", self.authentication_state)
        self.task_data = data.get("task_data", self.task_data) or {}
        self.retry_info = data.get("retry_info", self.retry_info) or {}
        self.executed_action_keys = set(data.get("executed_action_keys") or [])
        self.error = data.get("error", self.error)
        self.cancel_reason = data.get("cancel_reason", self.cancel_reason)
        self.created_at = float(data.get("created_at", self.created_at))
        self.updated_at = float(data.get("updated_at", self.updated_at))
        self.checkpoint = _scrub_secrets(data)

    def to_dict(self) -> dict[str, Any]:
        return _scrub_secrets(
            {
                "task_id": self.task_id,
                "goal": self.goal,
                "state": self.state.value,
                "backend": self.backend,
                "active_tab_id": self.active_tab_id,
                "current_url": self.current_url,
                "page_title": self.page_title,
                "completed_steps": [s.to_dict() for s in self.completed_steps],
                "pending_steps": list(self.pending_steps),
                "last_successful_action": self.last_successful_action,
                "current_observation": self.current_observation,
                "pending_permission": self.pending_permission,
                "authentication_state": self.authentication_state,
                "task_data": self.task_data,
                "retry_info": self.retry_info,
                "executed_action_keys": sorted(self.executed_action_keys),
                "error": self.error,
                "cancel_reason": self.cancel_reason,
                "created_at": self.created_at,
                "updated_at": self.updated_at,
            }
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BrowserTask":
        t = cls(task_id=str(data.get("task_id") or uuid.uuid4().hex[:12]), goal=str(data.get("goal", "")))
        t.apply_checkpoint(data)
        return t

    # --------------------------------------------------------------- resume
    def resume_plan(self) -> list[str]:
        """Return the list of pending actions that still need to run.

        Already-executed consequential actions are excluded so resume never
        repeats them.
        """
        out: list[str] = []
        for step in self.pending_steps:
            if step in self.executed_action_keys:
                continue
            out.append(step)
        return out


# ---------------------------------------------------------------------------
# Manager
# ---------------------------------------------------------------------------


class BrowserTaskManager:
    """In-memory + on-disk manager for browser tasks."""

    def __init__(self, storage_dir: Path | None = None) -> None:
        self._tasks: dict[str, BrowserTask] = {}
        self._storage_dir = storage_dir
        if storage_dir is not None:
            storage_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ crud
    def create(self, goal: str, *, backend: str | None = None, task_id: str | None = None) -> BrowserTask:
        tid = task_id or f"bt-{uuid.uuid4().hex[:10]}"
        task = BrowserTask(task_id=tid, goal=goal, backend=backend)
        self._tasks[tid] = task
        return task

    def get(self, task_id: str) -> BrowserTask | None:
        return self._tasks.get(task_id)

    def list(self) -> list[BrowserTask]:
        return list(self._tasks.values())

    def remove(self, task_id: str) -> bool:
        return self._tasks.pop(task_id, None) is not None

    # --------------------------------------------------------------- persist
    def save(self, task: BrowserTask) -> Path | None:
        """Persist a task checkpoint. Returns the written path or None."""
        if self._storage_dir is None:
            return None
        task.build_checkpoint()
        path = self._storage_dir / f"{task.task_id}.json"
        # Never write secrets: scrub again at the boundary.
        payload = _scrub_secrets(task.to_dict())
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return path

    def load(self, task_id: str) -> BrowserTask | None:
        if self._storage_dir is None:
            return None
        path = self._storage_dir / f"{task_id}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        task = BrowserTask.from_dict(data)
        self._tasks[task.task_id] = task
        return task

    def load_all(self) -> list[BrowserTask]:
        if self._storage_dir is None or not self._storage_dir.exists():
            return []
        out: list[BrowserTask] = []
        for path in sorted(self._storage_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            task = BrowserTask.from_dict(data)
            self._tasks[task.task_id] = task
            out.append(task)
        return out

    # --------------------------------------------------------------- helpers
    def find_by_state(self, state: BrowserTaskState) -> list[BrowserTask]:
        return [t for t in self._tasks.values() if t.state is state]

    def active_task(self) -> BrowserTask | None:
        for t in self._tasks.values():
            if t.state in {BrowserTaskState.RUNNING, BrowserTaskState.WAITING_FOR_USER,
                           BrowserTaskState.VERIFYING, BrowserTaskState.RECOVERING,
                           BrowserTaskState.PAUSED}:
                return t
        return None


def secret_keys() -> frozenset[str]:
    """Exposed for tests and callers that need the redaction set."""
    return _SECRET_KEYS


def is_allowed_transition(src: BrowserTaskState, dst: BrowserTaskState) -> bool:
    if src in _TERMINAL_STATES and dst != src:
        if not (src is BrowserTaskState.FAILED and dst is BrowserTaskState.RECOVERING):
            return False
    return dst in _ALLOWED_TRANSITIONS.get(src, frozenset()) or dst == src


def all_states() -> list[BrowserTaskState]:
    return list(BrowserTaskState)


__all__ = [
    "BrowserTaskState",
    "BrowserTask",
    "BrowserTaskStep",
    "BrowserTaskManager",
    "InvalidTransitionError",
    "is_allowed_transition",
    "all_states",
    "secret_keys",
]
