"""MCP tool adapter with outcome classification, timeouts, and observability."""

from __future__ import annotations

import asyncio
import copy
from enum import Enum
import hashlib
import json
import re
import time
from typing import Any

from config.config import Config
from tools.base import ExecutionStatus, Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo


class BrowserActionOutcome(str, Enum):
    """Explicit classification for MCP / browser tool execution results."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIALLY_SUCCEEDED = "partially_succeeded"
    TIMED_OUT = "timed_out"
    PERMISSION_DENIED = "permission_denied"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


_DEFAULT_TOOL_TIMEOUTS: dict[str, float] = {
    "bsk_page": 45.0,
    "bsk_session": 30.0,
    "bsk_inspect": 30.0,
    "bsk_interact": 30.0,
    "bsk_tabs": 30.0,
    "bsk_assist": 30.0,
    "bsk_plan": 30.0,
    "bsk_ledger": 20.0,
    "bsk_debug": 30.0,
    "bsk_video": 60.0,
    "bsk_record": 60.0,
}

_READ_ONLY_TOOLS = frozenset({"bsk_inspect", "bsk_ledger", "bsk_debug"})
_READ_ONLY_SESSION_ACTIONS = frozenset({"browsers", "list", "status", "sync"})
_READ_ONLY_TABS_ACTIONS = frozenset({"list", "status"})

_SECRET_KEY_RE = re.compile(r"(api[_-]?key|token|password|secret|authorization)", re.IGNORECASE)


def _redact_sensitive(value: Any) -> Any:
    """Recursively redact secret-looking keys from argument snapshots."""
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if _SECRET_KEY_RE.search(str(k)) else _redact_sensitive(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_sensitive(v) for v in value]
    return value


def _parse_json_payload(output: str, structured: dict[str, Any] | None) -> dict[str, Any] | None:
    if isinstance(structured, dict):
        return structured
    text = (output or "").strip()
    if not text:
        return None
    # bsk MCP sometimes returns multiple content blocks separated by newlines;
    # the first JSON block carries the structured action envelope.
    first_line = text.splitlines()[0].strip()
    for candidate in (text, first_line):
        if candidate.startswith("{"):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except ValueError:
                continue
    return None


def validate_bsk_semantics(tool_name: str, params: dict[str, Any]) -> list[str]:
    """Validate KRYTH Browser (`bsk_*`) semantic rules beyond JSON Schema."""
    if not isinstance(params, dict):
        return []
    errors: list[str] = []
    action = str(params.get("action") or "").lower()

    if tool_name == "bsk_session" and action == "sync" and params.get("context") is not None:
        errors.append(
            "Parameter 'context': 'context' does not apply to bsk_session(action='sync'); "
            "omit 'context' when syncing."
        )

    if tool_name == "bsk_session" and action == "open":
        for bad_key in ("agent_name", "project"):
            if params.get(bad_key) is not None:
                errors.append(
                    f"Parameter '{bad_key}': '{bad_key}' only applies to bsk_session(action='start'), not action='open'."
                )

    if tool_name == "bsk_interact":
        until_visible = params.get("until_visible")
        if isinstance(until_visible, str) and re.match(r"^@e\d+$", until_visible.strip()):
            errors.append(
                f"Parameter 'until_visible': '{until_visible}' is a VOM ref, not a CSS selector. "
                "Omit 'until_visible' and use 'sync_after=true' instead."
            )
        inner_params = params.get("params") if isinstance(params.get("params"), dict) else {}
        if action == "scroll_to" and any(k in inner_params for k in ("delta_x", "delta_y")):
            errors.append(
                "Parameter 'params.delta_x/delta_y': only apply to action='wheel', not 'scroll_to'."
            )

    return errors


def classify_mcp_outcome(
    output: str,
    is_error: bool,
    structured: dict[str, Any] | None = None,
) -> tuple[BrowserActionOutcome, dict[str, Any]]:
    """Classify an MCP tool reply into an explicit BrowserActionOutcome + details."""
    payload = _parse_json_payload(output, structured)
    lowered = (output or "").lower()

    if payload is None:
        if is_error or not (output or "").strip():
            # Ambiguous / unparseable error output must not be treated as success.
            if "timed out" in lowered or "timeout" in lowered:
                return BrowserActionOutcome.TIMED_OUT, {"timeout_source": "browser"}
            if "permission_denied" in lowered or "permission denied" in lowered:
                return BrowserActionOutcome.PERMISSION_DENIED, {}
            if "cancel" in lowered:
                return BrowserActionOutcome.CANCELLED, {}
            return (BrowserActionOutcome.UNKNOWN if is_error or not lowered else BrowserActionOutcome.FAILED), {}
        return BrowserActionOutcome.SUCCEEDED, {}

    code = str(payload.get("code") or "").lower()
    action_block = payload.get("action") if isinstance(payload.get("action"), dict) else {}
    action_err = action_block.get("error") if isinstance(action_block.get("error"), dict) else {}
    action_err_code = str(action_err.get("code") or "").lower()
    action_result = action_block.get("result") if isinstance(action_block.get("result"), dict) else None

    if code in {"cancelled", "request_cancelled"} or action_err_code in {"cancelled", "request_cancelled"}:
        return BrowserActionOutcome.CANCELLED, {"payload": payload}

    if code == "permission_denied" or action_err_code == "permission_denied":
        details: dict[str, Any] = {"payload": payload}
        err_data = action_err.get("data") or payload.get("data") or {}
        if isinstance(err_data, dict):
            details["permission_data"] = err_data
        msg = action_err.get("message") or payload.get("message")
        if msg:
            details["reason"] = str(msg)
        return BrowserActionOutcome.PERMISSION_DENIED, details

    if code in {"timeout", "timed_out", "deadline_exceeded"} or action_err_code in {"timeout", "timed_out", "deadline_exceeded"}:
        return BrowserActionOutcome.TIMED_OUT, {"timeout_source": "browser", "payload": payload}

    # Check if the primary browser action succeeded even though a post-check
    # (such as `until_visible` or post-action `sync_after`) caused `is_error=True`.
    if is_error and action_result is not None and (
        "actual_value" in action_result
        or "tab_id" in action_result
        or action_result.get("ok") is True
    ):
        return BrowserActionOutcome.PARTIALLY_SUCCEEDED, {
            "payload": payload,
            "action_result": action_result,
        }

    _KNOWN_ERROR_CODES = frozenset({
        "invalid_params", "permission_denied", "timeout", "timed_out",
        "deadline_exceeded", "cancelled", "request_cancelled", "internal_error",
        "not_found", "error", "failed", "unauthorized", "forbidden",
    })
    if is_error or payload.get("ok") is False or (code in _KNOWN_ERROR_CODES) or ("error" in payload):
        return BrowserActionOutcome.FAILED, {"payload": payload, "error_code": code or action_err_code}

    return BrowserActionOutcome.SUCCEEDED, {"payload": payload}


class MCPTool(Tool):

    def __init__(
            self,
            config: Config,
            client: MCPClient,
            tool_info: MCPToolInfo,
            name: str
        ) -> None:
        super().__init__(config)
        self._tool_info = tool_info
        self._client = client
        self.name = name
        self.description = self._tool_info.description

    @property
    def schema(self) -> dict[str, Any]:
        input_schema = copy.deepcopy(self._tool_info.input_schema or {})
        input_schema.setdefault("type", "object")
        input_schema.setdefault("properties", {})
        input_schema.setdefault("required", [])
        return input_schema

    def is_mutating(self, params: dict[str, Any]) -> bool:
        if self._is_read_only_call(params):
            return False
        return True

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation | None:
        if not self.is_mutating(invocation.params):
            return None
        is_browser = self.name.startswith("browser__") or self._tool_info.name.startswith("bsk_")
        if is_browser:
            from tools.browser.sensitivity import is_critical_browser_action

            action = str((invocation.params or {}).get("action") or "")
            critical = bool(
                self._tool_info.destructive_hint
                or is_critical_browser_action(action, params=invocation.params)
            )
            return ToolConfirmation(
                tool_name=self.name,
                params=invocation.params,
                description=(
                    f"Critical browser action {self.name}"
                    if critical
                    else f"Run MCP tool {self.name}"
                ),
                affected_paths=self.affected_paths(invocation),
                is_dangerous=critical,
                risk_level="high" if critical else "low",
            )
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Run MCP tool {self.name}",
            affected_paths=self.affected_paths(invocation),
            is_dangerous=bool(self._tool_info.destructive_hint),
            risk_level="high" if self._tool_info.destructive_hint else "medium",
        )

    kind = ToolKind.MCP

    def validate_params(self, params: dict[str, Any]) -> list[str]:
        errors = super().validate_params(params)
        if errors or not isinstance(params, dict):
            return errors
        errors.extend(validate_bsk_semantics(self._tool_info.name, params))
        return errors

    def _is_read_only_call(self, params: dict[str, Any]) -> bool:
        if self._tool_info.read_only_hint is True and not self._tool_info.destructive_hint:
            return True
        tool_name = self._tool_info.name
        if tool_name in _READ_ONLY_TOOLS:
            return True
        action = str((params or {}).get("action") or "").lower()
        if tool_name == "bsk_session" and action in _READ_ONLY_SESSION_ACTIONS:
            return True
        if tool_name == "bsk_tabs" and action in _READ_ONLY_TABS_ACTIONS:
            return True
        return False

    def _timeout_for_call(self, params: dict[str, Any]) -> float:
        base = _DEFAULT_TOOL_TIMEOUTS.get(
            self._tool_info.name,
            float(getattr(self.config.browser, "connection_timeout", 30.0)),
        )
        if self._tool_info.name == "bsk_session":
            base = min(base, float(getattr(self.config.browser, "connection_timeout", 30.0) or 30.0))
            base = max(5.0, base)
        raw_ms = (params or {}).get("timeout_ms") or (params or {}).get("wait_timeout_ms")
        if isinstance(raw_ms, (int, float)) and raw_ms > 0:
            # Respect caller timeout_ms up to a bounded 60s ceiling so a bad
            # call cannot stall the agent for several minutes.
            return min(max(float(raw_ms) / 1000.0 + 5.0, 5.0), 60.0)
        return base

    def execution_timeout(self, params: dict[str, Any]) -> float:
        """Keep the registry deadline just above the MCP transport deadline.

        MCPTool already enforces `_timeout_for_call` on the client call. The
        outer registry deadline must be slightly larger so the tool can return
        its structured timeout instead of being cancelled first (the old 5s
        read-only deadline cut off bsk_session/browsers before its own 30s
        timeout could report connection diagnostics).
        """
        return self._timeout_for_call(params or {}) + 5.0

    @staticmethod
    def _action_fingerprint(tool_name: str, params: dict[str, Any]) -> str:
        serialized = json.dumps({"tool": tool_name, "params": params}, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

    def _get_orchestrator(self):
        if not self._tool_info.name.startswith("bsk_"):
            return None
        orch = getattr(self._client, "_browser_orchestrator", None)
        if orch is None:
            from tools.browser.orchestrator import BrowserOrchestrator
            orch = BrowserOrchestrator(self._client)
            setattr(self._client, "_browser_orchestrator", orch)
        return orch

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        started_wall = time.time()
        started_perf = time.perf_counter()
        orchestrator = self._get_orchestrator()
        call_params = invocation.params
        orch_meta: dict[str, Any] = {}
        if orchestrator is not None:
            call_params, orch_meta = await orchestrator.prepare_params(
                self._tool_info.name,
                invocation.params,
                timeout_sec=self._timeout_for_call(invocation.params),
            )
        redacted_args = _redact_sensitive(call_params)
        timeout_sec = self._timeout_for_call(call_params)
        read_only = self._is_read_only_call(call_params)
        fingerprint = self._action_fingerprint(self._tool_info.name, call_params)

        in_flight = getattr(self._client, "_in_flight_actions", None)
        if not read_only and isinstance(in_flight, set):
            if fingerprint in in_flight:
                return ToolResult.error_result(
                    f"Duplicate concurrent browser action prevented for {self.name}. "
                    "Inspect current browser state before repeating.",
                    metadata={
                        "tool_name": self.name,
                        "validated_args": redacted_args,
                        "browser_outcome": BrowserActionOutcome.FAILED.value,
                        "transport_outcome": "skipped_duplicate",
                        "error_retryable": False,
                    },
                )
            in_flight.add(fingerprint)

        # Duplicate navigation prevention: if the active session is already on
        # the exact same normalized URL, reuse it instead of reloading.
        browser_state = getattr(self._client, "_browser_state", None)
        if isinstance(browser_state, dict):
            action = str((invocation.params or {}).get("action") or "").lower()
            req_url = (invocation.params or {}).get("url")
            if (
                isinstance(req_url, str)
                and req_url.strip()
                and not (invocation.params or {}).get("hard")
                and (
                    (self._tool_info.name == "bsk_page" and action == "navigate")
                    or (self._tool_info.name == "bsk_session" and action == "open")
                )
            ):
                norm_req = req_url.strip().rstrip("/")
                norm_cur = str(browser_state.get("current_url") or "").strip().rstrip("/")
                if norm_cur and norm_req == norm_cur and browser_state.get("context_id"):
                    if not read_only and isinstance(in_flight, set):
                        in_flight.discard(fingerprint)
                    return ToolResult.success_result(
                        json.dumps({
                            "reused_navigation": True,
                            "url": browser_state.get("current_url"),
                            "session_id": browser_state.get("session_id"),
                            "context_id": browser_state.get("context_id"),
                            "observation_id": browser_state.get("observation_id"),
                        }),
                        metadata={
                            "tool_name": self.name,
                            "validated_args": redacted_args,
                            "duration_ms": 0.0,
                            "transport_outcome": "reused_navigation",
                            "browser_outcome": BrowserActionOutcome.SUCCEEDED.value,
                            "error_retryable": False,
                        },
                    )

        reconnected = False
        try:
            try:
                result = await self._client.call_tool(
                    self._tool_info.name,
                    call_params,
                    timeout=timeout_sec,
                )
                transport_outcome = "ok"
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 2)
                action_name = str((call_params or {}).get("action") or "").lower()
                detail = (
                    f"MCP tool timeout after {timeout_sec:.0f}s calling {self.name}"
                    + (f" (action={action_name})" if action_name else "")
                    + "."
                )
                metadata: dict[str, Any] = {
                    "tool_name": self.name,
                    "validated_args": redacted_args,
                    "started_at": started_wall,
                    "duration_ms": duration_ms,
                    "transport_outcome": "timeout",
                    "timeout_source": "mcp_tool",
                    "timeout_seconds": timeout_sec,
                    "browser_outcome": BrowserActionOutcome.TIMED_OUT.value,
                    "error_retryable": False,
                }
                if self._tool_info.name == "bsk_session" and action_name == "browsers":
                    metadata["daemon_unavailable_suspected"] = True
                    detail += (
                        " The BSK daemon did not answer the browser listing request. "
                        "This is not an empty browser list: the daemon is unavailable, "
                        "not running, or blocked waiting for startup. Check `bsk doctor` "
                        "and start the external browser/daemon before retrying."
                    )
                else:
                    detail += " Inspect current browser state before deciding whether to retry."
                return ToolResult.error_result(detail, metadata=metadata)
            except (ConnectionError, BrokenPipeError, EOFError, RuntimeError) as exc:
                # Transport disconnect: attempt one clean reconnect.
                if hasattr(self._client, "reconnect"):
                    try:
                        await self._client.reconnect()
                        reconnected = True
                    except Exception as rec_exc:
                        duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 2)
                        return ToolResult.error_result(
                            f"MCP connection lost and reconnect failed: {rec_exc}",
                            metadata={
                                "tool_name": self.name,
                                "validated_args": redacted_args,
                                "started_at": started_wall,
                                "duration_ms": duration_ms,
                                "transport_outcome": "disconnected",
                                "browser_outcome": BrowserActionOutcome.UNKNOWN.value,
                                "error_retryable": False,
                            },
                        )
                else:
                    raise exc

                if read_only:
                    result = await self._client.call_tool(
                        self._tool_info.name,
                        call_params,
                        timeout=timeout_sec,
                    )
                    transport_outcome = "reconnected_ok"
                else:
                    duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 2)
                    return ToolResult.error_result(
                        f"MCP connection dropped during mutating action {self.name} and was reconnected. "
                        "Inspect current browser state before repeating this action.",
                        metadata={
                            "tool_name": self.name,
                            "validated_args": redacted_args,
                            "started_at": started_wall,
                            "duration_ms": duration_ms,
                            "transport_outcome": "reconnected_after_drop",
                            "reconnected": True,
                            "browser_outcome": BrowserActionOutcome.UNKNOWN.value,
                            "error_retryable": False,
                        },
                    )

            duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 2)
            output = result.get("output", "")
            is_error = bool(result.get("is_error", False))
            structured = result.get("structured")
            outcome, details = classify_mcp_outcome(output, is_error, structured)

            base_meta: dict[str, Any] = {
                "tool_name": self.name,
                "validated_args": redacted_args,
                "started_at": started_wall,
                "duration_ms": duration_ms,
                "transport_outcome": transport_outcome,
                "reconnected": reconnected,
                "browser_outcome": outcome.value,
                "structured": structured if structured is not None else details.get("payload"),
                "error_retryable": False,
                **orch_meta,
            }

            payload_obj = details.get("payload")
            if orchestrator is not None and isinstance(payload_obj, dict):
                orchestrator.update_from_payload(self._tool_info.name, call_params, payload_obj)

            if outcome == BrowserActionOutcome.SUCCEEDED:
                payload = details.get("payload")
                if isinstance(payload, dict):
                    state_store = getattr(self._client, "_browser_state", None)
                    if not isinstance(state_store, dict):
                        state_store = {}
                        setattr(self._client, "_browser_state", state_store)
                    if payload.get("session_id"):
                        state_store["session_id"] = payload["session_id"]
                    post = payload.get("post") if isinstance(payload.get("post"), dict) else {}
                    ctx_id = payload.get("context_id") or post.get("context_id")
                    obs_id = payload.get("observation_id") or post.get("observation_id")
                    if ctx_id:
                        state_store["context_id"] = ctx_id
                    if obs_id:
                        state_store["observation_id"] = obs_id
                    cur_url = payload.get("final_url") or payload.get("url")
                    if cur_url:
                        state_store["current_url"] = cur_url
                return ToolResult.success_result(
                    output,
                    metadata=base_meta,
                    execution_status=ExecutionStatus.ACTION_EXECUTED,
                    action_executed=True,
                )

            if outcome == BrowserActionOutcome.PARTIALLY_SUCCEEDED:
                return ToolResult.error_result(
                    f"Partial success ({self.name}): primary action executed but post-condition failed.\n{output}",
                    metadata={
                        **base_meta,
                        "action_result": details.get("action_result"),
                    },
                    execution_status=ExecutionStatus.TASK_PARTIAL,
                    action_executed=True,
                    state_changed=True,
                    expected_state_verified=False,
                )

            if outcome == BrowserActionOutcome.PERMISSION_DENIED:
                reason = details.get("reason") or "Permission denied by browser/extension policy."
                return ToolResult.error_result(
                    f"Permission denied ({self.name}): {reason}. "
                    "Sync session (`browser__bsk_session` action='sync') for a fresh context_id, "
                    "or request human intervention if the tab is human-owned.\n"
                    f"{output}",
                    metadata={
                        **base_meta,
                        "permission_data": details.get("permission_data"),
                    },
                    execution_status=ExecutionStatus.TASK_BLOCKED,
                )

            if outcome == BrowserActionOutcome.TIMED_OUT:
                return ToolResult.error_result(
                    f"Browser action timed out ({self.name}). Inspect current state before retrying.\n{output}",
                    metadata={
                        **base_meta,
                        "timeout_source": details.get("timeout_source", "browser"),
                    },
                )

            return ToolResult.error_result(
                output or f"MCP tool {self.name} failed with outcome={outcome.value}",
                metadata=base_meta,
            )

        except asyncio.CancelledError:
            raise
        except Exception as e:
            duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 2)
            return ToolResult.error_result(
                f"MCP Tool failed: {e}",
                metadata={
                    "tool_name": self.name,
                    "validated_args": redacted_args,
                    "started_at": started_wall,
                    "duration_ms": duration_ms,
                    "transport_outcome": "error",
                    "browser_outcome": BrowserActionOutcome.UNKNOWN.value,
                    "error_retryable": False,
                },
            )
        finally:
            if not read_only and isinstance(in_flight, set):
                in_flight.discard(fingerprint)
