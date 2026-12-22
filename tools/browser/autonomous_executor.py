"""Autonomous browser execution loop for KRYTH Browser 3.0."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from tools.browser.interaction_request import (
    BrowserInteractionRegistry,
    InteractionRequestType,
    InteractionStatus,
)
from tools.browser.authentication import (
    detect_authentication,
    AuthState,
)
from tools.browser.permission_manager import (
    BrowserPermissionManager,
    PermissionDecision,
    PermissionRequest,
    RiskLevel,
)
from tools.browser.task_state import (
    BrowserTask,
    BrowserTaskManager,
    BrowserTaskState,
    BrowserTaskStep,
    InvalidTransitionError,
)

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]
PlanFn = Callable[[BrowserTask, dict[str, Any]], Awaitable[dict[str, Any] | None]]
ObserveFn = Callable[[BrowserTask], Awaitable[dict[str, Any]]]
ExecuteFn = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
VerifyFn = Callable[[BrowserTask, dict[str, Any], dict[str, Any]], Awaitable[bool]]


@dataclass
class ExecutorResult:
    task_id: str
    state: str
    success: bool
    goal_achieved: bool
    actions_executed: int
    actions_failed: int
    cancelled: bool = False
    error: str | None = None
    final_url: str | None = None


class BrowserTaskCancelled(Exception):
    pass


class BrowserAutonomousExecutor:
    def __init__(
        self,
        *,
        task_manager: BrowserTaskManager,
        permission_manager: BrowserPermissionManager,
        interaction_registry: BrowserInteractionRegistry,
        browser_tool: Any,
        approval_manager: Any = None,
        emit: EmitFn | None = None,
        max_actions: int = 50,
        max_consecutive_failures: int = 3,
    ) -> None:
        self.task_manager = task_manager
        self.permission_manager = permission_manager
        self.interaction_registry = interaction_registry
        self.browser_tool = browser_tool
        self.approval_manager = approval_manager
        self.emit = emit
        self.max_actions = max_actions
        self.max_consecutive_failures = max_consecutive_failures
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._pause_requested: set[str] = set()
        self._resume_events: dict[str, asyncio.Event] = {}
        self._active_task_id: str | None = None

    async def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self.emit is None:
            return
        try:
            await self.emit(event_type, data)
        except Exception:
            pass

    def _event_fields(self, task: BrowserTask, **extra: Any) -> dict[str, Any]:
        """Common fields attached to every browser task lifecycle event."""
        fields: dict[str, Any] = {
            "task_id": task.task_id,
            "goal": task.goal,
            "state": task.state.value,
            "url": task.current_url,
            "tab_id": task.active_tab_id,
            "page_title": task.page_title,
            "completed_steps": len(task.completed_steps),
        }
        fields.update(extra)
        return fields

    def request_cancel(self, task_id: str) -> None:
        """Cooperatively cancel a running task.

        Safe to call from any thread/loop that shares the executor: it flips
        the cancel event, unblocks a paused task, and cancels any pending
        human-interaction requests so an approval wait unwinds immediately.
        """
        ev = self._cancel_events.get(task_id)
        if ev is not None:
            ev.set()
        resume = self._resume_events.get(task_id)
        if resume is not None:
            resume.set()
        try:
            self.interaction_registry.cancel_all_for_task(task_id)
        except Exception:
            pass

    def request_cancel_all(self) -> list[str]:
        """Cancel every task the executor knows about. Returns the task ids."""
        ids = list(self._cancel_events)
        try:
            active = self.task_manager.active_task()
        except Exception:
            active = None
        if active is not None and active.task_id not in ids:
            ids.append(active.task_id)
        for tid in ids:
            self.request_cancel(tid)
        return ids

    def request_pause(self, task_id: str) -> None:
        self._pause_requested.add(task_id)

    def request_resume(self, task_id: str) -> None:
        self._pause_requested.discard(task_id)
        ev = self._resume_events.get(task_id)
        if ev is not None:
            ev.set()

    def is_cancelled(self, task_id: str) -> bool:
        ev = self._cancel_events.get(task_id)
        return ev is not None and ev.is_set()

    def is_pause_requested(self, task_id: str) -> bool:
        return task_id in self._pause_requested

    def active_task_id(self) -> str | None:
        if self._active_task_id:
            return self._active_task_id
        try:
            active = self.task_manager.active_task()
        except Exception:
            return None
        return active.task_id if active is not None else None

    def _save(self, task: BrowserTask) -> None:
        task.build_checkpoint()
        self.task_manager.save(task)

    async def run_task(
        self,
        goal: str,
        *,
        backend: str | None = None,
        plan_fn: PlanFn | None = None,
        observe_fn: ObserveFn | None = None,
        execute_fn: ExecuteFn | None = None,
        verify_fn: VerifyFn | None = None,
        task_id: str | None = None,
    ) -> ExecutorResult:
        task = self.task_manager.create(goal, backend=backend, task_id=task_id)
        self._cancel_events[task.task_id] = asyncio.Event()
        self._resume_events[task.task_id] = asyncio.Event()
        self._active_task_id = task.task_id
        task.transition(BrowserTaskState.RUNNING)
        self._save(task)
        await self._emit("browser_task_created", self._event_fields(task, goal=goal))
        await self._emit("browser_task_started", self._event_fields(task))

        if observe_fn is None:
            observe_fn = self._default_observe
        if plan_fn is None:
            plan_fn = self._default_plan
        if execute_fn is None:
            execute_fn = self._default_execute
        if verify_fn is None:
            verify_fn = self._default_verify

        actions_executed = 0
        actions_failed = 0
        consecutive_failures = 0
        goal_achieved = False
        cancelled = False
        error: str | None = None

        try:
            while actions_executed + actions_failed < self.max_actions:
                if self.is_cancelled(task.task_id):
                    cancelled = True
                    raise BrowserTaskCancelled()

                # Pause gate: wait while the user asked us to pause, until
                # resumed or cancelled.
                if task.task_id in self._pause_requested:
                    task.mark_paused("Paused by user.")
                    self._save(task)
                    await self._emit("browser_task_paused", self._event_fields(task, reason="user"))
                    resume_ev = self._resume_events.setdefault(task.task_id, asyncio.Event())
                    while task.task_id in self._pause_requested:
                        if self.is_cancelled(task.task_id):
                            cancelled = True
                            raise BrowserTaskCancelled()
                        try:
                            await asyncio.wait_for(resume_ev.wait(), timeout=0.2)
                        except asyncio.TimeoutError:
                            continue
                        resume_ev.clear()
                        self._pause_requested.discard(task.task_id)
                    if task.state is BrowserTaskState.PAUSED:
                        task.transition(BrowserTaskState.RUNNING)
                    self._save(task)
                    await self._emit("browser_task_resumed", self._event_fields(task))

                if self.is_cancelled(task.task_id):
                    cancelled = True
                    raise BrowserTaskCancelled()

                # OBSERVE
                observation = await observe_fn(task)
                task.current_observation = observation
                task.current_url = observation.get("url", task.current_url)
                task.page_title = observation.get("title", task.page_title)
                task.active_tab_id = observation.get("tab_id", task.active_tab_id)
                task.updated_at = time.time()

                # Authentication detection (Phase 5): conservative check before
                # planning. If human intervention is required, run the handoff
                # flow and re-observe; do not let the planner act on an auth page.
                try:
                    auth_assessment = detect_authentication(observation)
                except Exception:
                    auth_assessment = None
                if auth_assessment is not None:
                    task.authentication_state = auth_assessment.state.value
                    if auth_assessment.requires_human:
                        await self._handle_authentication_handoff(
                            task, observation, auth_assessment
                        )
                        if task.is_terminal():
                            self._save(task)
                            if task.state == BrowserTaskState.CANCELLED:
                                cancelled = True
                                raise BrowserTaskCancelled()
                            error = task.error
                            break
                        # Fresh observation after handoff.
                        observation = await observe_fn(task)
                        task.current_observation = observation
                        task.current_url = observation.get("url", task.current_url)
                        task.page_title = observation.get("title", task.page_title)
                        task.active_tab_id = observation.get("tab_id", task.active_tab_id)
                        self._save(task)

                # PLAN
                action = await plan_fn(task, observation)
                if action is None:
                    goal_achieved = True
                    break

                action_name = str(action.get("action", "")).strip()
                params = dict(action.get("params") or {})
                description = str(action.get("description", action_name))
                risk = RiskLevel(action.get("risk", self.permission_manager.risk_for(action_name).value))
                is_consequential = bool(action.get("consequential", False))
                verify_expected = action.get("verify")

                # duplicate-action protection
                if is_consequential and task.has_executed(action_name, params):
                    task.pending_steps = [s for s in task.pending_steps if s != description]
                    self._save(task)
                    await self._emit("browser_task_progress", self._event_fields(task, skipped=description))
                    continue

                # PERMISSION
                perm_req = PermissionRequest(
                    action=action_name,
                    risk_level=risk,
                    site=_origin(task.current_url),
                    task_id=task.task_id,
                    params=params,
                    description=description,
                    tab_id=task.active_tab_id,
                )
                perm_result = await self.permission_manager.check(perm_req)

                if self.is_cancelled(task.task_id):
                    # Approval wait was cancelled underneath us (e.g. Stop pressed
                    # while the approval dialog was open).
                    cancelled = True
                    raise BrowserTaskCancelled()

                if perm_result.decision == PermissionDecision.DENY:
                    task.mark_failed(f"Permission denied for {action_name}.")
                    self._save(task)
                    await self._emit("browser_task_failed", self._event_fields(task, error=task.error))
                    error = task.error
                    break

                if perm_result.decision == PermissionDecision.NEEDS_CONFIRMATION:
                    task.transition(BrowserTaskState.APPROVAL_REQUIRED)
                    task.pending_permission = {
                        "action": action_name,
                        "params": params,
                        "description": description,
                    }
                    self._save(task)
                    req = await self.interaction_registry.create_request(
                        task_id=task.task_id,
                        request_type=InteractionRequestType.APPROVAL,
                        title=f"Approval required: {action_name}",
                        description=description,
                        tab_id=task.active_tab_id,
                        current_url=task.current_url,
                        required_input_type="boolean",
                    )
                    await self._emit("browser_approval_required", self._event_fields(
                        task,
                        request_id=req.request_id,
                        action=action_name,
                        risk_level=risk.value,
                        site=_origin(task.current_url),
                        tab_id=task.active_tab_id,
                        reason=f"{description or action_name}",
                    ))
                    # release input lock for human interaction
                    try:
                        self.browser_tool.set_paused(True)
                    except Exception:
                        pass

                    resp = await self.interaction_registry.await_response(req.request_id)
                    if self.is_cancelled(task.task_id):
                        cancelled = True
                        raise BrowserTaskCancelled()
                    observation = await observe_fn(task)
                    task.current_observation = observation
                    task.current_url = observation.get("url", task.current_url)

                    if resp is None or resp.status != InteractionStatus.RESPONDED or not resp.value:
                        if resp is not None and resp.status == InteractionStatus.CANCELLED:
                            cancelled = True
                            task.mark_cancelled("Cancelled while awaiting approval.")
                            raise BrowserTaskCancelled()
                        task.mark_cancelled("Approval not granted.")
                        self._save(task)
                        await self._emit("browser_task_cancelled", self._event_fields(
                            task, reason="approval_not_granted",
                        ))
                        cancelled = True
                        break
                    task.transition(BrowserTaskState.RUNNING)
                    task.pending_permission = None
                    self._save(task)
                    await self._emit("browser_task_resumed", self._event_fields(task, approved=True))
                    try:
                        self.browser_tool.set_paused(False)
                    except Exception:
                        pass

                if self.is_cancelled(task.task_id):
                    cancelled = True
                    raise BrowserTaskCancelled()

                # Form validation (Phase 6.2): ground fields in latest observation
                # and validate before executing fill/type/select actions.
                if action_name in ("fill", "type", "select_option"):
                    try:
                        from tools.browser.forms import extract_fields_from_observation, validate_field_value
                        obs_for_form = task.current_observation or observation
                        fields = extract_fields_from_observation(obs_for_form if isinstance(obs_for_form, dict) else {})
                        target_field = None
                        for f in fields:
                            if f.ref == str(params.get("selector") or "").strip():
                                target_field = f
                                break
                        if target_field is not None:
                            candidate_value = params.get("value")
                            if candidate_value is None:
                                candidate_value = params.get("text")
                            ok_val, val_err = validate_field_value(target_field, candidate_value)
                            if not ok_val:
                                step = BrowserTaskStep(
                                    index=actions_executed + actions_failed,
                                    action=action_name,
                                    params=params,
                                    started_at=time.time(),
                                )
                                step.finished_at = time.time()
                                step.succeeded = False
                                step.error = f"Form validation failed: {val_err}"
                                task.record_step(step)
                                actions_failed += 1
                                consecutive_failures += 1
                                await self._emit("browser_action_failed", self._event_fields(
                                    task, action=action_name, error=step.error,
                                ))
                                self._save(task)
                                continue
                    except Exception:
                        pass

                _download_id = None
                # Download lifecycle integration (Phase 6.2).
                if action_name == "download":
                    try:
                        from tools.browser.downloads import DownloadManager
                        dm = DownloadManager()
                        rec = dm.start(
                            task_id=task.task_id,
                            tab_id=task.active_tab_id,
                            filename=params.get("filename"),
                            url=params.get("url"),
                            destination=params.get("destination"),
                        )
                        _download_id = rec.download_id
                        await self._emit("browser_download_started", self._event_fields(
                            task, download_id=rec.download_id, filename=rec.filename,
                            tab_id=task.active_tab_id,
                        ))
                    except Exception:
                        pass

                # Upload lifecycle integration (Phase 6.2).
                if action_name in ("upload", "upload_file", "file_upload"):
                    try:
                        from tools.browser.uploads import validate_file_selection
                        paths = params.get("paths") or params.get("files") or params.get("path")
                        sels = validate_file_selection(paths, multiple=bool(params.get("multiple", True)))
                        await self._emit("browser_file_selection_required", self._event_fields(
                            task, tab_id=task.active_tab_id, selections=[s.to_dict() for s in sels],
                        ))
                        if any(not s.allowed for s in sels):
                            step = BrowserTaskStep(
                                index=actions_executed + actions_failed,
                                action=action_name,
                                params=params,
                                started_at=time.time(),
                            )
                            step.finished_at = time.time()
                            step.succeeded = False
                            step.error = "Upload path validation failed."
                            task.record_step(step)
                            actions_failed += 1
                            consecutive_failures += 1
                            await self._emit("browser_upload_failed", self._event_fields(
                                task, error=step.error, tab_id=task.active_tab_id,
                            ))
                            self._save(task)
                            continue
                        await self._emit("browser_upload_progress", self._event_fields(
                            task, tab_id=task.active_tab_id, status="uploading",
                        ))
                    except Exception:
                        pass

                # EXECUTE
                if task.state != BrowserTaskState.RUNNING:
                    try:
                        task.transition(BrowserTaskState.RUNNING)
                    except InvalidTransitionError:
                        pass
                await self._emit("browser_action_started", self._event_fields(
                    task, action=action_name, description=description,
                ))
                step = BrowserTaskStep(
                    index=actions_executed + actions_failed,
                    action=action_name,
                    params=params,
                    started_at=time.time(),
                )
                try:
                    result = await execute_fn(action_name, params)
                except Exception as exc:
                    result = {"ok": False, "error": str(exc), "outcome": "not_dispatched"}

                step.result = result
                step.finished_at = time.time()
                outcome = str(result.get("outcome") or "").strip().lower()
                if not outcome:
                    outcome = "acknowledged" if result.get("ok") else "not_dispatched"
                outcome_uncertain = outcome == "dispatched_unconfirmed"
                step.succeeded = bool(result.get("ok", False)) and not outcome_uncertain
                if outcome_uncertain:
                    step.error = (
                        "Outcome uncertain: the action was dispatched but the page did "
                        "not acknowledge it. Do not retry blindly; re-observe the page."
                    )
                elif not step.succeeded:
                    step.error = str(result.get("error") or "action failed")

                if result.get("tab_id"):
                    task.active_tab_id = result.get("tab_id")
                if result.get("url"):
                    task.current_url = result.get("url")

                # Structured verification (Phase 6.2): build a verification
                # result and emit pending before checking.
                try:
                    from tools.browser.verification import build_verification_result
                    _vr_pending = build_verification_result(
                        action_id=f"{task.task_id}:{step.index}",
                        task_id=task.task_id,
                        tab_id=task.active_tab_id,
                        action_type=action_name,
                        execution_status="executed" if step.succeeded else "failed",
                        verified=False,
                        uncertain=outcome_uncertain,
                        failed=(not step.succeeded and not outcome_uncertain),
                        evidence={"outcome": outcome},
                        retry_eligible=outcome_uncertain,
                    )
                    await self._emit("browser_verification_pending", self._event_fields(
                        task, action=action_name, verification=_vr_pending.to_dict(),
                    ))
                except Exception:
                    pass

                # VERIFY — for uncertain outcomes always re-observe before
                # deciding; a fresh observation is the only legitimate basis for
                # calling the action done.
                verified = False
                if step.succeeded or outcome_uncertain:
                    try:
                        verified = await verify_fn(task, action, result)
                    except Exception:
                        verified = False
                    if outcome_uncertain:
                        # The only path to success for an unacknowledged action.
                        step.succeeded = bool(verified)
                        if not step.succeeded:
                            step.error = (
                                "Outcome uncertain and not confirmed by re-observation; "
                                "refusing to treat the action as successful."
                            )
                        else:
                            step.error = None
                    elif verify_expected and not verified:
                        step.succeeded = False
                        step.error = f"Verification failed: {verify_expected}"

                if verify_expected and not outcome_uncertain:
                    step.succeeded = step.succeeded and verified
                # Emit verification result (Phase 6.2).
                try:
                    from tools.browser.verification import build_verification_result
                    _vr_final = build_verification_result(
                        action_id=f"{task.task_id}:{step.index}",
                        task_id=task.task_id,
                        tab_id=task.active_tab_id,
                        action_type=action_name,
                        execution_status="executed" if step.succeeded else "failed",
                        verified=bool(verified) and bool(step.succeeded),
                        uncertain=outcome_uncertain and not verified,
                        failed=(not step.succeeded),
                        evidence={"outcome": outcome, "verified": bool(verified)},
                        error=step.error,
                        retry_eligible=(not step.succeeded),
                    )
                    if not _vr_final.verified:
                        await self._emit("browser_verification_failed", self._event_fields(
                            task, action=action_name, verification=_vr_final.to_dict(),
                        ))
                except Exception:
                    pass
                # Download completion update (Phase 6.2).
                if _download_id is not None:
                    try:
                        from tools.browser.downloads import DownloadManager
                        dm = DownloadManager()
                        if step.succeeded:
                            dm.complete(_download_id, destination=params.get("destination"), verified=False)
                            rec = dm.get(_download_id)
                            if rec is not None:
                                if rec.status.value == "completed":
                                    await self._emit("browser_download_completed", self._event_fields(
                                        task, download_id=_download_id, filename=rec.filename,
                                        tab_id=task.active_tab_id,
                                    ))
                                else:
                                    await self._emit("browser_download_failed", self._event_fields(
                                        task, download_id=_download_id, error=rec.error,
                                        tab_id=task.active_tab_id,
                                    ))
                        else:
                            dm.fail(_download_id, step.error)
                            await self._emit("browser_download_failed", self._event_fields(
                                task, download_id=_download_id, error=step.error,
                                tab_id=task.active_tab_id,
                            ))
                    except Exception:
                        pass
                # Upload completion update (Phase 6.2).
                if action_name in ("upload", "upload_file", "file_upload"):
                    try:
                        if step.succeeded:
                            await self._emit("browser_upload_completed", self._event_fields(
                                task, tab_id=task.active_tab_id,
                            ))
                        else:
                            await self._emit("browser_upload_failed", self._event_fields(
                                task, error=step.error, tab_id=task.active_tab_id,
                            ))
                    except Exception:
                        pass

                task.record_step(step)

                if step.succeeded:
                    actions_executed += 1
                    consecutive_failures = 0
                    if is_consequential:
                        task.executed_action_keys.add(
                            f"{action_name}:{_stable_params(params)}"
                        )
                    task.last_successful_action = action_name
                    await self._emit("browser_action_completed", self._event_fields(
                        task, action=action_name, verified=verified, outcome=outcome,
                    ))
                else:
                    actions_failed += 1
                    consecutive_failures += 1
                    await self._emit("browser_action_failed", self._event_fields(
                        task, action=action_name, error=step.error, outcome=outcome,
                    ))
                    # RECOVER
                    # Retry policy (Phase 7.1): bounded, action-specific, cancel-aware.
                    try:
                        from tools.browser.retry_policy import RetryPolicy
                        _rp = RetryPolicy()
                        _eligible = _rp.eligible(
                            action_name,
                            consequential=is_consequential,
                            uncertain=outcome_uncertain,
                            auth_required=task.authentication_state not in (None, "", "authenticated"),
                            approval_pending=task.state == BrowserTaskState.APPROVAL_REQUIRED,
                        )
                    except Exception:
                        _eligible = False
                    if not _eligible:
                        task.mark_failed(f"Retry not eligible for {action_name}: {step.error}")
                        self._save(task)
                        await self._emit("browser_task_failed", self._event_fields(task, error=task.error))
                        error = task.error
                        break
                    if consecutive_failures >= self.max_consecutive_failures:
                        task.mark_failed(f"Too many consecutive failures: {step.error}")
                        self._save(task)
                        await self._emit("browser_task_failed", self._event_fields(task, error=task.error))
                        error = task.error
                        break
                    # Navigation recovery assessment (Phase 6.2).
                    try:
                        from tools.browser.navigation_recovery import assess_navigation
                        _nav = assess_navigation(
                            expected_url=task.current_url,
                            actual_url=(task.current_observation or {}).get("url") if isinstance(task.current_observation, dict) else task.current_url,
                            ready_state=(task.current_observation or {}).get("ready_state") if isinstance(task.current_observation, dict) else None,
                            previous_url=task.current_url,
                        )
                        await self._emit("browser_navigation_recovery", self._event_fields(
                            task, action=action_name, recovery=_nav.to_dict(),
                        ))
                    except Exception:
                        pass
                    # Bounded backoff (Phase 7.1).
                    try:
                        from tools.browser.retry_policy import RetryPolicy
                        _rp = RetryPolicy()
                        _rp.sleep(consecutive_failures, cancel_check=lambda: self.is_cancelled(task.task_id))
                    except Exception:
                        pass
                    if self.is_cancelled(task.task_id):
                        cancelled = True
                        raise BrowserTaskCancelled()
                    if task.state == BrowserTaskState.RUNNING:
                        try:
                            task.transition(BrowserTaskState.RECOVERING)
                        except InvalidTransitionError:
                            pass
                    await self._emit("browser_task_progress", self._event_fields(task, recovering=True))
                    if task.state == BrowserTaskState.RECOVERING:
                        try:
                            task.transition(BrowserTaskState.RUNNING)
                        except InvalidTransitionError:
                            pass

                self._save(task)
                await self._emit("browser_task_progress", self._event_fields(
                    task,
                    completed=len(task.completed_steps),
                    url=task.current_url,
                ))

            if not cancelled and not error and goal_achieved:
                task.mark_completed()
                self._save(task)
                await self._emit("browser_task_completed", self._event_fields(task, completed=len(task.completed_steps)))

        except BrowserTaskCancelled:
            cancelled = True
            error = self._mark_task_cancelled(task, "Cancelled by user.")
            await self._emit("browser_task_cancelled", self._event_fields(task, reason="user"))
        except asyncio.CancelledError:
            # Turn was interrupted (e.g. Stop pressed, bridge closing). Make sure
            # the task reaches a terminal state, the checkpoint is saved, and the
            # browser input lock is released before unwinding.
            cancelled = True
            error = self._mark_task_cancelled(task, "Cancelled by user.")
            await self._emit("browser_task_cancelled", self._event_fields(task, reason="interrupted"))
            raise
        except Exception as exc:
            task.mark_failed(str(exc))
            self._save(task)
            await self._emit("browser_task_failed", self._event_fields(task, error=str(exc)))
            error = str(exc)
        finally:
            self._cancel_events.pop(task.task_id, None)
            self._resume_events.pop(task.task_id, None)
            self._pause_requested.discard(task.task_id)
            if self._active_task_id == task.task_id:
                self._active_task_id = None

        return ExecutorResult(
            task_id=task.task_id,
            state=task.state.value,
            success=task.state == BrowserTaskState.COMPLETED,
            goal_achieved=goal_achieved,
            actions_executed=actions_executed,
            actions_failed=actions_failed,
            cancelled=cancelled,
            error=error,
            final_url=task.current_url,
        )

    async def _default_observe(self, task: BrowserTask) -> dict[str, Any]:
        from tools.base import ToolInvocation
        from pathlib import Path
        from tools.browser.observation import parse_observation
        try:
            # Use the snapshot action so the observation carries grounded
            # @eN element refs, headings, landmarks, viewport, ready_state,
            # console errors and inaccessible-frame counts (Phase 4).
            r = await self.browser_tool.execute(
                ToolInvocation(params={"action": "snapshot", "tab_id": task.active_tab_id}, cwd=Path.cwd())
            )
            base = {"url": task.current_url, "title": task.page_title, "tab_id": task.active_tab_id}
            if not (r.success and getattr(r, "metadata", None)):
                return base
            br = r.metadata.get("browser_result", {})
            if not isinstance(br, dict):
                return base
            base["url"] = br.get("url", base["url"])
            base["title"] = br.get("title", base["title"])
            base["tab_id"] = br.get("tab_id", base["tab_id"])
            # Structured, bounded observation from the raw bridge result.
            structured = parse_observation(br, source="dom")
            obs = structured.to_dict()
            # Preserve tab_id (not part of BrowserObservation) and raw snapshot
            # text so the model still sees the grounded @eN lines.
            obs["tab_id"] = base["tab_id"]
            if br.get("snapshot") is not None and obs.get("snapshot") is None:
                obs["snapshot"] = br.get("snapshot")
            if obs.get("url") is None:
                obs["url"] = base["url"]
            if obs.get("title") is None:
                obs["title"] = base["title"]
            if obs.get("text") is None:
                obs["text"] = br.get("text")
            task.current_url = obs.get("url", task.current_url)
            task.page_title = obs.get("title", task.page_title)
            task.active_tab_id = obs.get("tab_id", task.active_tab_id)
            return obs
        except Exception as exc:
            return {"url": task.current_url, "title": task.page_title, "tab_id": task.active_tab_id, "error": str(exc)}

    async def _default_plan(self, task: BrowserTask, observation: dict[str, Any]) -> dict[str, Any] | None:
        return None

    async def _default_execute(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        from tools.base import ToolInvocation
        from pathlib import Path
        try:
            r = await self.browser_tool.execute(
                ToolInvocation(params={"action": action, **params}, cwd=Path.cwd())
            )
            if r.success:
                br = r.metadata.get("browser_result", {}) if getattr(r, "metadata", None) else {}
                return {"ok": True, **br, "text": r.output}
            return {"ok": False, "error": r.error or "failed"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def _default_verify(self, task: BrowserTask, action: dict[str, Any], result: dict[str, Any]) -> bool:
        # An unacknowledged action is never "verified" by its own dispatch echo;
        # only a fresh observation can say what happened.
        if str(result.get("outcome") or "").lower() == "dispatched_unconfirmed":
            return False
        return bool(result.get("ok", False))

    async def _handle_authentication_handoff(self, task: BrowserTask, observation: dict[str, Any], assessment: Any) -> None:
        """Pause the task, request human authentication, verify, resume."""
        from tools.browser.authentication import AuthState
        state_value = getattr(assessment, "state", None)
        try:
            auth_state = state_value.value if hasattr(state_value, "value") else str(state_value)
        except Exception:
            auth_state = str(state_value)

        # Map auth state -> task state.
        if auth_state == AuthState.CAPTCHA_REQUIRED.value:
            target_state = BrowserTaskState.CAPTCHA_REQUIRED
            title = "CAPTCHA challenge detected"
            rtype = InteractionRequestType.CAPTCHA
        elif auth_state == AuthState.OTP_REQUIRED.value:
            target_state = BrowserTaskState.OTP_REQUIRED
            title = "One-time code required"
            rtype = InteractionRequestType.OTP
        elif auth_state == AuthState.MFA_REQUIRED.value:
            target_state = BrowserTaskState.AUTHENTICATION_REQUIRED
            title = "Multi-factor authentication required"
            rtype = InteractionRequestType.MFA
        elif auth_state == AuthState.OAUTH_AUTHORIZATION.value:
            target_state = BrowserTaskState.AUTHENTICATION_REQUIRED
            title = "Authorization required"
            rtype = InteractionRequestType.GOOGLE_AUTHORIZATION
        elif auth_state == AuthState.SESSION_EXPIRED.value:
            target_state = BrowserTaskState.AUTHENTICATION_REQUIRED
            title = "Session expired - reauthentication required"
            rtype = InteractionRequestType.MANUAL_BROWSER_INTERACTION
        else:
            target_state = BrowserTaskState.AUTHENTICATION_REQUIRED
            title = "Authentication required"
            rtype = getattr(assessment, "interaction_type", None) or InteractionRequestType.MANUAL_BROWSER_INTERACTION

        try:
            task.transition(target_state)
        except InvalidTransitionError:
            try:
                task.transition(BrowserTaskState.AUTHENTICATION_REQUIRED)
            except InvalidTransitionError:
                pass
        task.authentication_state = auth_state
        self._save(task)
        await self._emit("browser_task_progress", self._event_fields(task, auth=auth_state))

        description = getattr(assessment, "reason", "") or "Please complete authentication in the browser."
        # OAuth: explain requesting app if available.
        try:
            meta = getattr(assessment, "details", {}) or {}
            app = meta.get("application") or meta.get("app")
            if app and auth_state == AuthState.OAUTH_AUTHORIZATION.value:
                description = f"{app} is requesting authorization. {description}"
        except Exception:
            pass

        req = await self.interaction_registry.create_request(
            task_id=task.task_id,
            request_type=rtype,
            title=title,
            description=description,
            tab_id=task.active_tab_id,
            current_url=task.current_url,
            required_input_type=("code" if rtype in (InteractionRequestType.OTP, InteractionRequestType.MFA) else None),
            metadata={"auth_state": auth_state, "reason": description},
        )

        try:
            self.browser_tool.set_paused(True)
        except Exception:
            pass

        resp = await self.interaction_registry.await_response(req.request_id)
        if self.is_cancelled(task.task_id):
            raise BrowserTaskCancelled()

        if resp is None:
            # expired
            req.status = InteractionStatus.EXPIRED
            try:
                task.mark_failed("Authentication interaction expired.")
            except Exception:
                pass
            self._save(task)
            await self._emit("browser_task_failed", self._event_fields(task, error=task.error))
            try:
                self.browser_tool.set_paused(False)
            except Exception:
                pass
            return

        if resp.status == InteractionStatus.CANCELLED:
            task.mark_cancelled("Cancelled during authentication.")
            self._save(task)
            await self._emit("browser_task_cancelled", self._event_fields(task, reason="user"))
            raise BrowserTaskCancelled()

        if resp.status != InteractionStatus.RESPONDED:
            task.mark_failed("Authentication not completed.")
            self._save(task)
            await self._emit("browser_task_failed", self._event_fields(task, error=task.error))
            try:
                self.browser_tool.set_paused(False)
            except Exception:
                pass
            return

        # Re-observe and verify.
        try:
            task.transition(BrowserTaskState.VERIFYING)
        except InvalidTransitionError:
            pass
        self._save(task)
        await self._emit("browser_task_progress", self._event_fields(task, verifying=True))

        # Use default observe (observe_fn not available in this helper).
        try:
            obs = await self._default_observe(task)
        except Exception:
            obs = {"url": task.current_url, "title": task.page_title, "tab_id": task.active_tab_id}
        task.current_observation = obs
        task.current_url = obs.get("url", task.current_url)
        task.page_title = obs.get("title", task.page_title)
        task.active_tab_id = obs.get("tab_id", task.active_tab_id)

        new_assessment = detect_authentication(obs)
        task.authentication_state = new_assessment.state.value
        verified = (not new_assessment.requires_human) and new_assessment.state in (
            AuthState.AUTHENTICATED, AuthState.AUTH_COMPLETE, AuthState.UNKNOWN,
        )
        # For session expired, require no longer expired.
        if auth_state == AuthState.SESSION_EXPIRED.value:
            verified = new_assessment.state not in (AuthState.SESSION_EXPIRED, AuthState.LOGIN_REQUIRED, AuthState.LOGGED_OUT)

        if not verified:
            task.mark_failed("Authentication verification failed.")
            self._save(task)
            await self._emit("browser_task_failed", self._event_fields(task, error=task.error))
            try:
                self.browser_tool.set_paused(False)
            except Exception:
                pass
            return

        # Success: resume.
        try:
            task.transition(BrowserTaskState.RUNNING)
        except InvalidTransitionError:
            try:
                task.transition(BrowserTaskState.WAITING_FOR_USER)
                task.transition(BrowserTaskState.RUNNING)
            except InvalidTransitionError:
                pass
        task.authentication_state = AuthState.AUTHENTICATED.value
        self._save(task)
        await self._emit("browser_task_resumed", self._event_fields(task, authenticated=True))
        try:
            self.browser_tool.set_paused(False)
        except Exception:
            pass

    def _mark_task_cancelled(self, task: BrowserTask, reason: str) -> str:
        """Terminal cleanup for a cancelled task: state, checkpoint, release."""
        try:
            if not task.is_terminal():
                task.mark_cancelled(reason)
        except Exception:
            try:
                task.state = BrowserTaskState.CANCELLED
                task.cancel_reason = reason
            except Exception:
                pass
        try:
            self._save(task)
        except Exception:
            pass
        self._cleanup_task(task.task_id)
        return reason

    def _cleanup_task(self, task_id: str) -> None:
        try:
            self.interaction_registry.cancel_all_for_task(task_id)
        except Exception:
            pass
        try:
            self.permission_manager.clear_task(task_id)
        except Exception:
            pass
        try:
            self.browser_tool.set_paused(False)
        except Exception:
            pass


def _origin(url: str | None) -> str | None:
    if not url:
        return None
    try:
        from urllib.parse import urlparse
        p = urlparse(url)
        if not p.scheme or not p.netloc:
            return None
        return f"{p.scheme}://{p.netloc}"
    except Exception:
        return None


def _stable_params(params: dict[str, Any]) -> str:
    import json
    try:
        return json.dumps(params, sort_keys=True, default=str)
    except Exception:
        return str(params)


__all__ = [
    "BrowserAutonomousExecutor",
    "ExecutorResult",
    "BrowserTaskCancelled",
]
