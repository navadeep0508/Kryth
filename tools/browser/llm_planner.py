"""LLM-backed browser planner adapter for KRYTH Browser 3.0 (Phase 3).

This module connects KRYTH's existing model/provider infrastructure to
``BrowserAutonomousExecutor`` via a ``plan_fn``. It does NOT create a
second agent loop or a second model client: callers pass in the existing
``LLMClient`` (or a fake callable for deterministic tests) and the planner
reuses it.

The planner produces a single structured next action per call (or ``None``
when the goal is complete). The executor remains the authority for action
execution and permission enforcement.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Protocol

from config.config import Config

# Allowed browser action types (must match InternalBrowserTool actions).
ALLOWED_ACTIONS: frozenset[str] = frozenset({
    "navigate", "click", "fill", "type", "select_option", "press_key",
    "snapshot", "read_state", "get_page_state", "read_page", "get_elements",
    "get_accessibility_tree", "evaluate", "wait", "wait_for", "verify",
    "scroll", "back", "forward", "reload", "refresh", "screenshot",
    "create_tab", "close_tab", "switch_tab", "list_tabs", "upload_file",
})

CONSEQUENTIAL_ACTIONS: frozenset[str] = frozenset({
    "submit", "send", "delete", "purchase", "pay", "transfer",
})


@dataclass
class BrowserPlanAction:
    """Validated structured plan for one browser action."""
    step_id: str
    action: str
    target: str = ""
    target_id: str | None = None  # grounded element id from observation
    params: dict[str, Any] = field(default_factory=dict)
    expected_result: str = ""
    risk: str = "low"  # low|medium|high|critical
    consequential: bool = False
    verification: str = ""

    def to_executor_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "action": self.action,
            "description": self.target or self.action,
            "params": dict(self.params),
            "risk": self.risk,
            "consequential": self.consequential,
            "verify": self.verification or None,
            "target_id": self.target_id,
            "expected_result": self.expected_result,
        }


class PlanValidationError(ValueError):
    pass


def validate_plan_action(raw: dict[str, Any], observation: dict[str, Any] | None = None) -> BrowserPlanAction:
    """Validate and normalize a raw plan dict into a BrowserPlanAction.

    Raises PlanValidationError on malformed/unsupported/ungrounded plans.
    """
    if not isinstance(raw, dict):
        raise PlanValidationError("plan must be an object")
    step_id = str(raw.get("step_id") or raw.get("stepId") or "").strip()
    if not step_id:
        raise PlanValidationError("missing step_id")
    action = str(raw.get("action") or "").strip().lower()
    if action not in ALLOWED_ACTIONS:
        raise PlanValidationError(f"unsupported action: {action!r}")
    target = str(raw.get("target") or "").strip()
    target_id = raw.get("target_id") or raw.get("targetId")
    if target_id is not None:
        target_id = str(target_id).strip() or None
    params = raw.get("params") or {}
    if not isinstance(params, dict):
        raise PlanValidationError("params must be an object")
    risk = str(raw.get("risk") or "low").strip().lower()
    if risk not in {"low", "medium", "high", "critical"}:
        raise PlanValidationError(f"invalid risk: {risk!r}")
    consequential = bool(raw.get("consequential", False))
    # Grounding check: if target_id provided, it must exist in observation elements.
    if target_id is not None and observation is not None:
        elements = _extract_elements(observation)
        if elements and target_id not in elements:
            raise PlanValidationError(f"target_id {target_id!r} not found in observation")
    # If action requires a target and none given, reject.
    if action in {"click", "fill", "type", "select_option", "upload_file"} and not (target_id or target or params.get("selector") or params.get("ref")):
        raise PlanValidationError(f"action {action!r} requires a grounded target")
    if action == "navigate" and not (params.get("url") or target):
        raise PlanValidationError("navigate requires a url")
    if action == "press_key" and not (params.get("key") or target):
        raise PlanValidationError("press_key requires a key")
    if action == "wait_for" and not (params.get("text") or params.get("selector") or params.get("url_contains")):
        raise PlanValidationError("wait_for requires text, selector, or url_contains")
    if action == "upload_file" and not params.get("path"):
        raise PlanValidationError("upload_file requires a path")
    expected_result = str(raw.get("expected_result") or raw.get("expectedResult") or "").strip()
    verification = str(raw.get("verification") or raw.get("verify") or "").strip()

    # Inject target_id into params when present and not already there.
    # webview_tool expects `selector` (while some planners/executors use `ref` / `target_id`).
    if target_id is not None:
        params = dict(params)
        params.setdefault("target_id", target_id)
        params.setdefault("ref", target_id)
        params.setdefault("selector", target_id)
    elif params.get("ref") and not params.get("selector"):
        params = dict(params)
        params["selector"] = str(params["ref"]).strip()
    elif action in {"click", "fill", "type", "select_option", "upload_file"} and target and not params.get("selector"):
        params = dict(params)
        params["selector"] = target

    return BrowserPlanAction(
        step_id=step_id,
        action=action,
        target=target,
        target_id=target_id,
        params=params,
        expected_result=expected_result,
        risk=risk,
        consequential=consequential,
        verification=verification,
    )


def _extract_elements(observation: dict[str, Any]) -> set[str]:
    """Pull element ids/refs from an observation (best-effort).

    Disabled/hidden/non-enabled targets are excluded so the planner cannot
    ground an action against an element that is not actually actionable.
    """
    ids: set[str] = set()
    # common shapes
    for key in ("elements", "refs", "targets", "nodes"):
        val = observation.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    # Skip disabled/hidden/non-enabled targets when metadata
                    # is present; missing metadata keeps the ref (permissive).
                    disabled = item.get("disabled")
                    visible = item.get("visible", True)
                    enabled = item.get("enabled", True)
                    if disabled is True or visible is False or enabled is False:
                        continue
                    for k in ("id", "ref", "selector", "name"):
                        v = item.get(k)
                        if isinstance(v, str) and v:
                            ids.add(v)
                elif isinstance(item, str):
                    ids.add(item)
    # nested browser_result
    br = observation.get("browser_result")
    if isinstance(br, dict):
        ids |= _extract_elements(br)
    # text scan for @eN style refs
    text = observation.get("text") or observation.get("vom") or ""
    if isinstance(text, str):
        for m in re.findall(r"@\w+", text):
            ids.add(m)
    return ids


class LLMCallable(Protocol):
    async def __call__(self, messages: list[dict[str, Any]]) -> str: ...


class LLMBrowserPlanner:
    """Planner adapter. ``llm`` may be an LLMCallable or an LLMClient.

    For production, pass the existing LLMClient; the planner calls
    ``chat_completion(..., stream=False)`` and collects the text.
    For tests, pass an async callable returning a JSON string.
    """

    def __init__(
        self,
        *,
        llm: Any,
        config: Config | None = None,
        max_history: int = 8,
    ) -> None:
        self.llm = llm
        self.config = config
        self.max_history = max_history
        self._history: list[dict[str, Any]] = []

    def _is_llm_client(self) -> bool:
        return hasattr(self.llm, "chat_completion")

    async def _call_llm(self, messages: list[dict[str, Any]]) -> str:
        if self._is_llm_client():
            text_parts: list[str] = []
            async for ev in self.llm.chat_completion(messages, stream=False):
                if getattr(ev, "text_delta", None) and getattr(ev.text_delta, "content", None):
                    text_parts.append(ev.text_delta.content)
                # non-stream complete may carry text_delta on MESSAGE_COMPLETE
                tc = getattr(ev, "tool_calls", None)
                if tc:
                    # planner may return a tool call; treat its arguments as JSON
                    for t in tc:
                        args = getattr(t, "arguments", None)
                        if args is not None:
                            if isinstance(args, str):
                                text_parts.append(args)
                            else:
                                text_parts.append(json.dumps(args))
                if getattr(ev, "text_delta", None) is None and getattr(ev, "finish_reason", None):
                    pass
            return "".join(text_parts).strip()
        # fake callable
        res = await self.llm(messages)
        if isinstance(res, str):
            return res
        return json.dumps(res)

    def _build_messages(self, task: Any, observation: dict[str, Any]) -> list[dict[str, Any]]:
        goal = getattr(task, "goal", str(task))
        completed_raw = getattr(task, "completed_steps", []) or []
        completed = []
        for s in completed_raw[-self.max_history:]:
            try:
                completed.append(s.to_dict() if hasattr(s, "to_dict") else s)
            except Exception:
                completed.append(str(s))
        pending = getattr(task, "pending_steps", []) or []
        current_url = getattr(task, "current_url", None) or observation.get("url")
        title = getattr(task, "page_title", None) or observation.get("title")
        active_tab = getattr(task, "active_tab_id", None) or observation.get("tab_id")

        system = (
            "You are KRYTH's browser planning module. Given a user goal and the latest "
            "browser observation, output ONE next action as strict JSON. "
            "Never invent element IDs, selectors, URLs, or page state; targets must be "
            "grounded in the observation. If the goal is complete, output {\"done\": true}. "
            "If the target is ambiguous or missing, output {\"clarify\": \"...\"}. "
            "Allowed actions: " + ", ".join(sorted(ALLOWED_ACTIONS)) + ". "
            "Responsive/collapsed UI: in narrow viewports, search bars and other inputs may be collapsed behind an icon (for example a magnifying glass). If a fill target is not visible, do NOT keep retrying fill on it - first click the toggle/search icon to expand it, or scroll it into view, then fill. After submitting a search or navigating, always verify the URL changed before assuming the action succeeded; when appropriate, prefer navigating directly to a search URL (e.g. https://www.youtube.com/results?search_query=...) instead of typing into a collapsed search box. "
            "Schema: {\"step_id\": str, \"action\": str, \"target\": str, "
            "\"target_id\": str|null, \"params\": object, \"expected_result\": str, "
            "\"risk\": \"low|medium|high|critical\", \"consequential\": bool, "
            "\"verification\": str}."
        )
        user = {
            "goal": goal,
            "current_url": current_url,
            "title": title,
            "active_tab": active_tab,
            "completed_steps": completed,
            "pending_steps": pending[:self.max_history],
            "observation": _trim_observation(observation),
        }
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
        ]

    async def plan(self, task: Any, observation: dict[str, Any]) -> dict[str, Any] | None:
        """Return an executor-compatible action dict, or None if done/clarify."""
        messages = self._build_messages(task, observation)
        raw_text = await self._call_llm(messages)
        self._history.append({"messages": messages, "raw": raw_text})
        if len(self._history) > self.max_history * 2:
            self._history = self._history[-self.max_history:]

        parsed = _parse_json(raw_text)
        if parsed is None:
            # Malformed -> request re-observation rather than guessing.
            return None
        if parsed.get("done"):
            return None
        if parsed.get("clarify"):
            # Signal clarification via a special action handled by executor.
            return {
                "action": "clarify",
                "description": str(parsed.get("clarify")),
                "params": {},
                "risk": "low",
                "consequential": False,
            }
        try:
            action = validate_plan_action(parsed, observation)
        except PlanValidationError:
            # Reject malformed plan; let executor re-observe/retry.
            return None
        return action.to_executor_dict()

    def make_plan_fn(self) -> Callable[[Any, dict[str, Any]], Awaitable[dict[str, Any] | None]]:
        async def _plan(task: Any, observation: dict[str, Any]) -> dict[str, Any] | None:
            return await self.plan(task, observation)
        return _plan


def _trim_observation(obs: dict[str, Any]) -> dict[str, Any]:
    """Bound the observation sent to the model."""
    out = dict(obs)
    for key in ("text", "vom", "html", "snapshot"):
        v = out.get(key)
        if isinstance(v, str) and len(v) > 4000:
            out[key] = v[:4000] + "...[truncated]"
    # Bound element lists.
    for key in ("elements", "refs", "targets", "nodes"):
        v = out.get(key)
        if isinstance(v, list) and len(v) > 60:
            out[key] = v[:60]
    # Bound headings/landmarks/console errors.
    for key in ("headings", "landmarks", "console_errors"):
        v = out.get(key)
        if isinstance(v, list) and len(v) > 40:
            out[key] = v[:40]
    # Bound nested browser_result.
    br = out.get("browser_result")
    if isinstance(br, dict):
        out["browser_result"] = _trim_observation(br)
    return out


def _parse_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    # strip code fences
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    # try to extract first {...}
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            return None
    return None


__all__ = [
    "ALLOWED_ACTIONS",
    "BrowserPlanAction",
    "LLMBrowserPlanner",
    "PlanValidationError",
    "validate_plan_action",
]
