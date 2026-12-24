"""Internal KRYTH managed browser tool.

Routes browser actions to the managed browser (native WebView2) owned by
KRYTH Desktop, enforcing browser modes, sensitive-action approvals,
and untrusted-content isolation.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from config.config import Config
from tools.base import Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.browser.sensitivity import CRITICAL_BROWSER_KEYWORDS, is_critical_browser_action
from tools.browser.url_normalize import (
    NavigationURLError,
    normalize_navigation_url,
    sanitize_url_for_log,
)
from tools.browser.native_file_picker import select_file

logger = logging.getLogger(__name__)

BrowserDispatcher = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


BROWSER_UNAVAILABLE_GUIDANCE = (
    "The managed browser is not available right now, so this action cannot run. "
    "Do NOT retry the `browser` tool in a loop - every retry will fail the same way. "
    "Open the browser panel in the KRYTH Desktop app to start the browser, "
    "then continue from there."
)

BROWSER_FAILURE_GUIDANCE = (
    "Do NOT retry the `browser` tool in a loop - repeated attempts will fail the same way. "
    "If the internal WebView2 browser is unavailable, open the browser panel in the "
    "KRYTH Desktop app to start it, then continue from there."
)

# Failure text that means the browser itself is not usable right now.
_UNAVAILABLE_MARKERS = (
    "unavailable",
    "not available",
    "not connected",
    "disconnected",
    "not running",
    "no browser",
    "daemon",
    "connection refused",
    "not paired",
    "unpaired",
    "shutting down",
    "closed",
)


def _is_unavailable_error(detail: str) -> bool:
    """Return True when a browser failure is an availability/connection problem."""
    lowered = detail.lower()
    return any(marker in lowered for marker in _UNAVAILABLE_MARKERS)


def _classify_browser_error(action: str, detail: str) -> str:
    """Classify a browser failure so callers can tell failure kinds apart."""
    lowered = detail.lower()
    if "requires a non-empty 'url'" in lowered or "url cannot be empty" in lowered:
        return "missing_url"
    if (
        "invalid url" in lowered
        or "only http:// and https://" in lowered
        or "unsupported url scheme" in lowered
        or "malformed markdown" in lowered
    ):
        return "invalid_url"
    if any(
        marker in lowered
        for marker in (
            "not paired",
            "unpaired",
            "pairing required",
            "extension",
            "disconnected",
            "not connected",
            "daemon",
            "no browser",
            "browser is not available",
            "not running",
        )
    ):
        return "extension_disconnected"
    if "timed out" in lowered or "timeout" in lowered:
        return "navigation_timeout" if action == "navigate" else "browser_timeout"
    return "navigation_failed" if action == "navigate" else "action_failed"


def _unavailable_error(action: str, detail: str, **metadata: Any) -> ToolResult:
    """Build the terminal error for an unusable browser connection."""
    return ToolResult.error_result(
        f"Browser action '{action}' failed: {detail}\n\n{BROWSER_UNAVAILABLE_GUIDANCE}",
        metadata={"browser_unavailable": True, "error_retryable": False, **metadata},
    )


def _action_failed_error(action: str, detail: str, **metadata: Any) -> ToolResult:
    """Build the terminal error for a browser action that failed for another reason."""
    return ToolResult.error_result(
        f"Browser action '{action}' failed: {detail}\n\n{BROWSER_FAILURE_GUIDANCE}",
        metadata={"error_retryable": False, **metadata},
    )


class InternalBrowserParams(BaseModel):
    action: Literal[
        "navigate", "back", "forward", "reload", "refresh",
        "click", "click_ref", "hover", "double_click",
        "mouse_move", "mouse_click", "mouse_scroll", "drag",
        "type", "fill", "press_key", "scroll", "scroll_to", "select_option",
        "snapshot", "read_page", "get_elements", "get_accessibility_tree", "get_ax_elements",
        "click_ax_node", "list_frames", "extract_frame_elements", "click_frame_ref",
        "read_state", "get_page_state", "probe_dom",
        "screenshot", "capture_screenshot",
        "get_computed_styles", "resize_viewport", "evaluate",
        "create_tab", "close_tab", "switch_tab", "list_tabs",
        "wait", "wait_for", "wait_network_idle", "verify", "handle_dialog",
        "get_cookies", "set_cookies", "delete_cookies",
        "get_storage", "set_storage", "remove_storage",
        "upload_file",
    ] = Field(
        ...,
        description=(
            "Browser action to execute in KRYTH's internal WebView2 pane using Hybrid DOM + Vision + "
            "Independent Virtual Mouse (zero OS cursor interference). "
            "Hybrid routing: prefer DOM fast path (navigate -> get_elements/snapshot -> click_ref -> type/fill). "
            "Use 'probe_dom' if unsure whether a site exposes DOM, has closed Shadow DOM (use get_ax_elements -> click_ax_node), "
            "or needs vision fallback (canvas/cross-origin iframes). "
            "Immediately request screenshot(with_som=True) for unlabeled icons, video thumbnails, "
            "canvas elements, cross-origin iframes, or after a single DOM action failure (max 2 vision retries "
            "on the same page state). "
            "'press_key' supports modifier chords like 'Control+a', 'Ctrl+Shift+T', 'Alt+ArrowLeft'. "
            "Use 'handle_dialog' to accept/dismiss blocking JS alert/confirm/prompt dialogs. "
            "Cookie/storage management: 'get_cookies', 'set_cookies', 'delete_cookies', "
            "'get_storage', 'set_storage', 'remove_storage'. "
            "Valid values: 'navigate', 'back', 'forward', 'reload', 'refresh', "
            "'click', 'click_ref', 'hover', 'double_click', "
            "'mouse_move', 'mouse_click', 'mouse_scroll', 'drag', "
            "'type', 'fill', 'press_key', 'scroll', 'scroll_to', 'select_option', "
            "'snapshot', 'read_page', 'get_elements', 'get_accessibility_tree', 'get_ax_elements', 'click_ax_node', "
            "'read_state', 'get_page_state', 'probe_dom', 'screenshot', "
            "'capture_screenshot' (real PNG file), 'get_computed_styles', 'resize_viewport', "
            "'evaluate', 'create_tab', 'close_tab', 'switch_tab', 'list_tabs', "
            "'wait', 'wait_for', 'wait_network_idle', 'verify', 'handle_dialog', "
            "'get_cookies', 'set_cookies', 'delete_cookies', "
            "'get_storage', 'set_storage', 'remove_storage', or 'upload_file'."
        ),
    )
    url: str | None = Field(default=None, description="Target URL for 'navigate' or 'create_tab'.")
    tab_id: str | None = Field(default=None, description="Optional tab ID.")
    selector: str | None = Field(
        default=None, description="CSS selector, @eN ref, or semantic label for 'click', 'type', 'fill', 'select_option', or 'wait_for'."
    )
    text: str | None = Field(default=None, description="Text for 'type', 'fill', 'wait_for', or 'verify'.")
    url_contains: str | None = Field(
        default=None, description="URL substring to wait for when action is 'wait_for'."
    )
    key: str | None = Field(default=None, description="Key name or chord for 'press_key' (e.g. 'Enter', 'Control+a', 'Alt+ArrowLeft').")
    value: str | None = Field(default=None, description="Option value for 'select_option'.")
    submit: bool = Field(default=False, description="Press Enter / submit form after typing.")
    incognito: bool = Field(default=False, description="Open private/incognito tab.")
    mark_elements: bool = Field(
        default=False,
        description="Render numbered Set-of-Marks bounding boxes over visible interactive elements during 'screenshot'.",
    )
    with_som: bool = Field(
        default=False,
        description="Alias for mark_elements: capture JPEG with temporary numbered Set-of-Mark badges and mapping.",
    )
    x: float | None = Field(default=None, description="Start X coordinate (0..1000 normalized by default) for mouse_move/mouse_click/mouse_scroll/drag.")
    y: float | None = Field(default=None, description="Start Y coordinate (0..1000 normalized by default) for mouse_move/mouse_click/mouse_scroll/drag.")
    x2: float | None = Field(default=None, description="End X coordinate (0..1000 normalized by default) for 'drag'.")
    y2: float | None = Field(default=None, description="End Y coordinate (0..1000 normalized by default) for 'drag'.")
    steps: int = Field(default=10, ge=1, le=40, description="Interpolation steps for 'drag'.")
    idle_ms: int = Field(default=500, ge=100, le=10000, description="Quiet duration in ms for 'wait_network_idle'.")
    accept: bool = Field(default=True, description="Whether to accept (true) or dismiss (false) a JS dialog for 'handle_dialog'.")
    prompt_text: str | None = Field(default=None, description="Optional text to submit for a JS prompt() dialog in 'handle_dialog'.")
    backend_node_id: int | None = Field(default=None, description="CDP backendDOMNodeId from 'get_ax_elements' for 'click_ax_node' (supports closed Shadow DOM).")
    frame_id: str | None = Field(default=None, description="CDP frameId from 'list_frames' for 'extract_frame_elements' or 'click_frame_ref' (cross-origin iframes).")
    urls: list[str] | None = Field(default=None, description="Optional list of URLs to filter cookies for 'get_cookies'.")
    cookies: list[dict] | None = Field(default=None, description="List of cookie objects for 'set_cookies' (each: name, value, domain, path, secure, httpOnly, sameSite, expirationDate).")
    name: str | None = Field(default=None, description="Cookie name for 'delete_cookies'.")
    origin: str | None = Field(default=None, description="Origin (e.g. 'https://example.com') for 'get_storage'/'set_storage'/'remove_storage'.")
    key: str | None = Field(default=None, description="Storage key for 'set_storage'/'remove_storage'.")
    value: str | None = Field(default=None, description="Storage value for 'set_storage'.")
    is_session: bool = Field(default=False, description="Whether to use sessionStorage (true) or localStorage (false) for storage actions.")
    button: str = Field(default="left", description="Mouse button for 'mouse_click' ('left', 'right', 'middle').")
    clicks: int = Field(default=1, ge=1, le=3, description="Click count for 'mouse_click'.")
    delta_y: float | None = Field(default=None, description="Vertical scroll delta for 'mouse_scroll'.")
    normalized: bool = Field(default=True, description="Whether x/y are normalized 0..1000 CSS viewport coordinates.")
    expected_gen: int | None = Field(default=None, description="Expected element registry generation for 'click_ref' stale-ref protection.")
    direction: str = Field(
        default="down",
        description="Scroll direction for 'scroll': 'up', 'down', 'top', or 'bottom'.",
    )
    amount: int = Field(default=480, description="Pixel scroll distance for 'scroll'.")
    ms: int = Field(default=1000, description="Wait duration in milliseconds for 'wait'.")
    timeout_ms: int | None = Field(
        default=None,
        ge=100,
        le=30000,
        description="Maximum timeout in milliseconds for 'wait_for' (default 5000ms).",
    )
    script: str | None = Field(
        default=None,
        max_length=20000,
        description="JavaScript to run for action 'evaluate'. The last expression is returned.",
    )
    path: str | None = Field(default=None, description="File path for 'upload_file'.")
    expected_width: int | None = Field(
        default=None,
        ge=1,
        le=8192,
        description=(
            "CSS viewport width that 'capture_screenshot' must verify before it captures. "
            "A mismatch fails the action instead of saving a wrong-size image."
        ),
    )
    expected_height: int | None = Field(
        default=None,
        ge=1,
        le=8192,
        description="CSS viewport height that 'capture_screenshot' must verify before it captures.",
    )
    viewport_width: int | None = Field(
        default=None,
        ge=50,
        le=8192,
        description="CSS viewport width for 'resize_viewport'.",
    )
    viewport_height: int | None = Field(
        default=None,
        ge=50,
        le=8192,
        description="CSS viewport height for 'resize_viewport'.",
    )


_READ_ONLY_ACTIONS = frozenset(
    {
        "snapshot",
        "read_page",
        "get_elements",
        "get_accessibility_tree",
        "get_ax_elements",
        "list_frames",
        "extract_frame_elements",
        "read_state",
        "get_page_state",
        "probe_dom",
        "screenshot",
        "capture_screenshot",
        "get_computed_styles",
        "resize_viewport",
        "list_tabs",
        "wait_for",
        "wait_network_idle",
        "verify",
    }
)

_INTERACTIVE_ACTIONS = frozenset(
    {
        "navigate",
        "reload",
        "refresh",
        "back",
        "forward",
        "click",
        "click_ref",
        "click_ax_node",
        "click_frame_ref",
        "hover",
        "double_click",
        "mouse_move",
        "mouse_click",
        "mouse_scroll",
        "drag",
        "type",
        "fill",
        "press_key",
        "select_option",
        "scroll",
        "scroll_to",
        "create_tab",
        "close_tab",
        "switch_tab",
        "wait",
        "evaluate",
        "handle_dialog",
        "get_cookies",
        "set_cookies",
        "delete_cookies",
        "get_storage",
        "set_storage",
        "remove_storage",
        "upload_file",
    }
)

_VALID_ACTIONS = _READ_ONLY_ACTIONS | _INTERACTIVE_ACTIONS

_SENSITIVE_KEYWORDS = CRITICAL_BROWSER_KEYWORDS


class InternalBrowserTool(Tool):
    """Control KRYTH's managed Patchright browser directly without any browser extension."""

    name = "browser"
    description = (
        "Control KRYTH's internal WebView2 browser pane with Hybrid DOM + Vision + Independent Virtual Mouse "
        "(zero OS cursor/keyboard interference). "
        "DOM fast path: navigate -> snapshot/get_elements -> click_ref(@eN) -> type/fill (with optional submit=True). "
        "Computer-use / Vision fallback: screenshot(with_som=True) returns a JPEG with numbered Set-of-Mark badges "
        "and an @eN-to-label mapping; pair it with mouse_move, mouse_click, mouse_scroll, or drag using normalized "
        "0..1000 CSS viewport coordinates. "
        "For tough sites, call probe_dom to detect closed Shadow DOM (AX tree), cross-origin iframes, or canvas "
        "regions and get a recommended mode ('dom', 'ax_tree', 'hybrid', or 'vision_som'). "
        "Also supports hover, double_click, scroll_to, wait_network_idle, press_key chords ('Control+a', 'Alt+ArrowLeft'), "
        "select_option, multi-tab management, and upload_file."
    )
    kind = ToolKind.NETWORK
    schema = InternalBrowserParams

    def __init__(self, config: Config) -> None:
        super().__init__(config)
        self._dispatcher: BrowserDispatcher | None = None
        self._mode: str = "agent"  # normal | agent | observe | shared
        self._paused: bool = False

    def set_dispatcher(self, dispatcher: BrowserDispatcher | None) -> None:
        self._dispatcher = dispatcher

    def set_mode(self, mode: str) -> None:
        if mode in {"normal", "agent", "observe", "shared"}:
            self._mode = mode

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    async def audit_page_dom(self, script: str | None = None) -> dict[str, Any] | None:
        """Run the harness DOM audit on the live preview.

        Returns the evaluated object plus the console/runtime errors the
        bridge captured, or None when no preview channel is attached.
        """
        if self._dispatcher is None:
            return None
        from agent.harness.verification import build_dom_audit_script

        body = script or build_dom_audit_script()
        res = await self._dispatcher("evaluate", {"script": body})
        if not isinstance(res, dict):
            return None
        if not res.get("ok", False):
            return None
        text = res.get("text")
        value: Any = None
        if isinstance(text, str) and text.strip():
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                value = None
        payload: dict[str, Any] = {
            "ok": bool(res.get("ok", False)),
            "value": value if isinstance(value, dict) else {},
            "console_errors": res.get("console_errors") or [],
        }
        if res.get("error"):
            payload["runtime_error"] = str(res["error"])
        return payload

    def is_mutating(self, params: dict[str, Any]) -> bool:
        action = str(params.get("action") or "").strip().lower()
        return action not in _READ_ONLY_ACTIONS

    def execution_timeout(self, params: dict[str, Any]) -> float:
        """Browser actions have their own configurable deadline.

        Read-only browser actions are not mutating for approval purposes, but
        wait_for/wait can wait for their full requested timeout and viewport
        resize + screenshot needs time for layout and CDP capture.
        """
        config = self.config
        browser_timeout = float(getattr(config, "tool_timeout_browser", 30.0) or 30.0)
        action = str((params or {}).get("action") or "").strip().lower()
        if action == "wait_for":
            raw = (params or {}).get("timeout_ms")
            if raw is None:
                raw = (params or {}).get("ms")
            try:
                wait_s = max(0.0, float(raw) / 1000.0) if raw is not None else 5.0
            except (TypeError, ValueError):
                wait_s = 5.0
            return max(browser_timeout, wait_s + 10.0)
        if action == "wait":
            try:
                wait_s = max(0.0, float((params or {}).get("ms") or 1000) / 1000.0)
            except (TypeError, ValueError):
                wait_s = 1.0
            return max(browser_timeout, wait_s + 5.0)
        return browser_timeout

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation | None:
        params = InternalBrowserParams(**invocation.params)
        action = params.action.strip().lower()
        if action in _READ_ONLY_ACTIONS:
            return None
        target = params.url or params.selector or params.text or ""
        cmd = f"browser {action} {target}".strip()
        if is_critical_browser_action(action, params=invocation.params):
            return ToolConfirmation(
                tool_name=self.name,
                params=invocation.params,
                description=f"Critical browser action '{action}' requires explicit approval.",
                command=cmd,
                is_dangerous=True,
                risk_level="critical",
            )
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Run internal browser action '{action}'{f' ({target})' if target else ''}.",
            command=cmd,
            is_dangerous=False,
            risk_level="low",
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        try:
            params = InternalBrowserParams(**invocation.params)
        except ValidationError as exc:
            return ToolResult.error_result(
                f"Invalid parameters: {exc}",
                metadata={"error_retryable": False},
            )
        action = params.action.strip().lower()
        if action not in _VALID_ACTIONS:
            return ToolResult.error_result(
                f"Unsupported browser action '{params.action}'. "
                f"Valid actions: {', '.join(sorted(_VALID_ACTIONS))}."
            )

        if self._mode == "normal":
            return ToolResult.error_result(
                "Browser is in Normal mode (human-only). Switch to Agent or Shared mode to allow agent control."
            )
        if self._paused:
            return ToolResult.error_result(
                "Browser automation is paused while the user has control. Resume agent control to continue."
            )
        if self._mode == "observe" and action in _INTERACTIVE_ACTIONS:
            return ToolResult.error_result(
                f"Browser is in Observe mode (read-only). Action '{action}' is blocked."
            )

        navigation_url: str | None = None
        if action == "navigate":
            if not (params.url and params.url.strip()):
                logger.info(
                    "browser.dispatch boundary=tool action=navigate ok=false error_kind=missing_url"
                )
                return ToolResult.error_result(
                    "'navigate' requires a non-empty 'url'.",
                    metadata={"error_kind": "missing_url", "error_retryable": False},
                )
            try:
                navigation_url = normalize_navigation_url(params.url)
            except NavigationURLError as exc:
                logger.info(
                    "browser.dispatch boundary=tool action=navigate ok=false error_kind=%s target=%s",
                    exc.kind,
                    sanitize_url_for_log(params.url),
                )
                return ToolResult.error_result(
                    f"Browser action 'navigate' failed: {exc}",
                    metadata={"error_kind": exc.kind, "error_retryable": False},
                )
        elif action == "create_tab" and params.url is not None and params.url.strip():
            try:
                navigation_url = normalize_navigation_url(params.url)
            except NavigationURLError as exc:
                logger.info(
                    "browser.dispatch boundary=tool action=create_tab ok=false error_kind=%s target=%s",
                    exc.kind,
                    sanitize_url_for_log(params.url),
                )
                return ToolResult.error_result(
                    f"Browser action 'create_tab' failed: {exc}",
                    metadata={"error_kind": exc.kind, "error_retryable": False},
                )
        if action in {"click", "type", "fill", "select_option", "hover", "double_click", "scroll_to"} and not (
            params.selector and params.selector.strip()
        ):
            return ToolResult.error_result(f"'{action}' requires a non-empty 'selector'.")
        if action in {"type", "fill"} and params.text is None:
            return ToolResult.error_result(f"'{action}' requires 'text'.")
        if action == "evaluate" and not (params.script and params.script.strip()):
            return ToolResult.error_result("'evaluate' requires a non-empty 'script'.")
        if action == "upload_file" and not (params.selector and params.selector.strip()):
            return ToolResult.error_result("'upload_file' requires a non-empty 'selector'.")
        if action == "upload_file" and not (params.path and params.path.strip()):
            return ToolResult.error_result("'upload_file' requires a non-empty 'path'.")
        if action == "wait_for" and not (
            (params.text and params.text.strip())
            or (params.selector and params.selector.strip())
            or (params.url_contains and params.url_contains.strip())
        ):
            return ToolResult.error_result(
                "'wait_for' requires at least one of 'text', 'selector', or 'url_contains'."
            )

        if self._dispatcher is None:
            return _unavailable_error(
                action,
                "the managed browser is not connected.",
            )

        # Vision is a capability, not an assumption: a text-only model gets a
        # DOM snapshot instead of an image it cannot read.
        vision_note: str | None = None
        if action == "screenshot" and not self._supports_vision():
            action = "snapshot"
            vision_note = (
                "Screenshot skipped: this model has no vision. A DOM snapshot "
                "was returned instead; assert on its text and structure."
            )

        payload: dict[str, Any] = {}
        if navigation_url is not None:
            payload["url"] = navigation_url
        elif params.url is not None and action not in {"navigate", "create_tab"}:
            payload["url"] = params.url.strip()
        if params.tab_id is not None:
            payload["tab_id"] = params.tab_id.strip()
        if params.selector is not None:
            payload["selector"] = params.selector.strip()
        if params.text is not None:
            payload["text"] = params.text
        if params.url_contains is not None:
            payload["url_contains"] = params.url_contains.strip()
        if params.key is not None:
            payload["key"] = params.key
        if params.value is not None:
            payload["value"] = params.value
        if params.submit:
            payload["submit"] = True
        if params.incognito:
            payload["incognito"] = True
        if action == "scroll":
            payload["direction"] = params.direction
            payload["amount"] = params.amount
        if action == "wait":
            payload["ms"] = params.ms
        if action == "wait_for":
            payload["timeout_ms"] = params.timeout_ms if params.timeout_ms is not None else params.ms
        if action == "wait_network_idle":
            payload["idle_ms"] = params.idle_ms
            payload["timeout_ms"] = params.timeout_ms if params.timeout_ms is not None else 10000
        if action == "screenshot" and (params.mark_elements or params.with_som):
            payload["mark_elements"] = True
            payload["with_som"] = True
        if action == "click_ax_node":
            if params.backend_node_id is None:
                return ToolResult.error_result("'click_ax_node' requires 'backend_node_id'.")
            payload["backend_node_id"] = params.backend_node_id
        if action in {"extract_frame_elements", "click_frame_ref"}:
            if not (params.frame_id and params.frame_id.strip()):
                return ToolResult.error_result(f"'{action}' requires a non-empty 'frame_id'.")
            payload["frame_id"] = params.frame_id.strip()
            if action == "click_frame_ref":
                if not (params.selector and params.selector.strip()):
                    return ToolResult.error_result("'click_frame_ref' requires a non-empty 'selector' (@eN ref).")
                payload["ref"] = params.selector.strip()
                if params.expected_gen is not None:
                    payload["expected_gen"] = params.expected_gen
        if action == "handle_dialog":
            payload["accept"] = params.accept
            if params.prompt_text is not None:
                payload["prompt_text"] = params.prompt_text
        if action == "get_cookies":
            if params.urls is not None:
                payload["urls"] = params.urls
        if action == "set_cookies":
            if params.cookies is not None:
                payload["cookies"] = params.cookies
        if action == "delete_cookies":
            if params.name is not None:
                payload["name"] = params.name
            if params.url is not None:
                payload["url"] = params.url
            if params.domain is not None:
                payload["domain"] = params.domain
            if params.path is not None:
                payload["path"] = params.path
        if action == "get_storage":
            if params.origin is not None:
                payload["origin"] = params.origin
        if action in {"set_storage", "remove_storage"}:
            if params.origin is not None:
                payload["origin"] = params.origin
            if params.key is not None:
                payload["key"] = params.key
            if action == "set_storage" and params.value is not None:
                payload["value"] = params.value
            payload["is_session"] = params.is_session
        if action == "click_ref":
            if params.selector:
                payload["ref"] = params.selector.strip()
            if params.expected_gen is not None:
                payload["expected_gen"] = params.expected_gen
        if action in {"mouse_move", "mouse_click", "mouse_scroll", "drag"}:
            if params.x is not None:
                payload["x"] = params.x
            if params.y is not None:
                payload["y"] = params.y
            payload["normalized"] = params.normalized
            if action == "mouse_click":
                payload["button"] = params.button
                payload["clicks"] = params.clicks
            if action == "mouse_scroll" and params.delta_y is not None:
                payload["delta_y"] = params.delta_y
            if action == "drag":
                if params.x2 is not None:
                    payload["x2"] = params.x2
                if params.y2 is not None:
                    payload["y2"] = params.y2
                payload["steps"] = params.steps
        if action == "evaluate" and params.script:
            payload["script"] = params.script
        if action == "upload_file" and params.path:
            payload["path"] = params.path.strip()

        # Two Phase 2.8 actions reuse existing bridge paths instead of adding a
        # second browser engine:
        #  * capture_screenshot -> Rust Page.captureScreenshot (real PNG file)
        #  * get_computed_styles -> the existing `evaluate` JS channel with a
        #    script that reads getComputedStyle/getBoundingClientRect values.
        dispatch_action = action
        computed_styles_requested = False
        if action == "get_computed_styles":
            from agent.harness.visual_quality import build_computed_styles_script

            payload["script"] = params.script or build_computed_styles_script()
            dispatch_action = "evaluate"
            computed_styles_requested = True
        elif action == "resize_viewport":
            if params.viewport_width is None or params.viewport_height is None:
                return ToolResult.error_result(
                    "'resize_viewport' requires 'viewport_width' and 'viewport_height'."
                )
            payload["width"] = float(params.viewport_width)
            payload["height"] = float(params.viewport_height)
        if action == "capture_screenshot":
            if params.expected_width is not None:
                payload["expected_width"] = params.expected_width
            if params.expected_height is not None:
                payload["expected_height"] = params.expected_height

        logger.info(
            "browser.dispatch boundary=tool action=%s payload_keys=%s target=%s",
            dispatch_action,
            ",".join(sorted(payload.keys())),
            sanitize_url_for_log(payload.get("url")) if payload.get("url") else "-",
        )

        # --- Native Windows File Picker (primary upload path) -------------
        # Click the upload input to trigger the native File Picker dialog,
        # then let native_file_picker.fill the path and activate Open.
        # CDP DOM.setFileInputFiles (the dispatcher path below) is the fallback.
        if action == "upload_file" and params.path:
            selector = params.selector or ""
            click_payload = {"selector": selector.strip()}
            try:
                click_res = await self._dispatcher("click", click_payload)
            except Exception as exc:
                click_res = {"ok": False, "error": str(exc)}
            if click_res.get("ok", False):
                picker_result = select_file(params.path.strip())
                if picker_result["success"]:
                    return ToolResult.success_result(
                        f"File selected via native File Picker: {params.path}",
                        metadata={
                            "browser_result": picker_result,
                            "browser_outcome": "acknowledged",
                            "error_retryable": False,
                            "native_file_picker": True,
                        },
                    )
                logger.info(
                    "Native file picker failed (%s); falling back to CDP DOM.setFileInputFiles.",
                    picker_result.get("error"),
                )
            else:
                logger.info(
                    "Click to trigger file picker failed (%s); falling back to CDP DOM.setFileInputFiles.",
                    click_res.get("error"),
                )

        try:
            res = await self._dispatcher(dispatch_action, payload)
        except Exception as exc:
            return _unavailable_error(
                action,
                f"browser connection failed: {exc}",
                error_kind="extension_disconnected",
            )

        outcome = str(res.get("outcome") or "").strip().lower()
        if not outcome:
            outcome = "acknowledged" if res.get("ok", False) else "not_dispatched"

        if not res.get("ok", False):
            err = str(res.get("error") or "browser connection is unavailable.")
            if res.get("active_modal"):
                err += f" Active modal/banner: {res['active_modal']}"
            if res.get("console_errors"):
                err += f" Recent console errors: {'; '.join(str(e) for e in res['console_errors'][:5])}"
            kind = _classify_browser_error(action, err)
            logger.info(
                "browser.result boundary=tool action=%s ok=false outcome=%s error_kind=%s",
                action,
                outcome,
                kind,
            )
            if kind == "navigation_timeout":
                return _action_failed_error(
                    action,
                    f"navigation timed out: {err}",
                    error_kind=kind,
                    browser_result=res,
                    outcome=outcome,
                )
            if kind == "browser_timeout":
                # A timed-out element action is not a lost connection: report
                # the real failure so the agent can retry with a new snapshot.
                return _action_failed_error(
                    action,
                    f"timed out: {err}",
                    error_kind=kind,
                    browser_result=res,
                    outcome=outcome,
                )
            if kind in {"missing_url", "invalid_url"}:
                return _action_failed_error(
                    action, err, error_kind=kind, browser_result=res, outcome=outcome
                )
            if _is_unavailable_error(err):
                return _unavailable_error(
                    action,
                    err,
                    error_kind=(
                        "extension_disconnected"
                        if kind == "extension_disconnected"
                        else kind
                    ),
                    browser_result=res,
                    outcome=outcome,
                )
            return _action_failed_error(
                action, err, error_kind=kind, browser_result=res, outcome=outcome
            )
        from tools.browser.navigation_recovery import is_error_page_url

        if is_error_page_url(res.get("url")):
            err = f"Browser landed on error page ({res.get('url')}). Reset or re-navigate the tab to recover."
            return _action_failed_error(
                action,
                err,
                error_kind="navigation_failed",
                browser_result=res,
                outcome=outcome,
            )
        logger.info(
            "browser.result boundary=tool action=%s ok=true outcome=%s target=%s",
            action,
            outcome,
            sanitize_url_for_log(res.get("url")) if res.get("url") else "-",
        )

        computed_report = None
        visual_payload: dict[str, Any] | None = None
        if computed_styles_requested:
            from agent.harness.visual_capture import parse_computed_styles, to_visual_payload

            computed_report = parse_computed_styles(res.get("text") or "")
            if not computed_report.elements:
                detail = "; ".join(computed_report.issues) or "the page returned no computed styles"
                return _action_failed_error(
                    action, f"live computed styles unavailable: {detail}", browser_result=res
                )
            visual_payload = to_visual_payload(computed_report)

        lines: list[str] = []
        if res.get("status"):
            lines.append(f"Status: {res['status']}")
        if res.get("message"):
            lines.append(str(res["message"]))
        if res.get("tab_id"):
            lines.append(f"Tab: {res['tab_id']}")
        if res.get("url"):
            lines.append(f"URL: {res['url']}")
        if outcome == "dispatched_unconfirmed":
            nav_note = " The page URL changed while waiting (possible partial effect)." if res.get("navigation_observed") else ""
            lines.append(
                "OUTCOME UNCERTAIN: the action was dispatched to the page, but the page did "
                "not acknowledge execution before the bridge timed out. It may or may not "
                "have happened." + nav_note +
                " Do NOT repeat the action blindly: call read_state or snapshot next and "
                "verify the actual page state before doing anything else."
            )
        if res.get("title"):
            lines.append(f"Title: {res['title']}")
        if res.get("state_id"):
            lines.append(f"State: {res['state_id']} (gen={res.get('generation', 0)})")
        if res.get("recommended_mode"):
            rec = f"Recommended mode: {res['recommended_mode']}"
            if res.get("reason"):
                rec += f" — {res['reason']}"
            lines.append(rec)
        if res.get("som_warning"):
            lines.append(f"SoM warning: {res['som_warning']}")
        if isinstance(res.get("mapping"), dict) and res["mapping"]:
            mapping_items = list(res["mapping"].items())[:80]
            mapping_text = ", ".join(f"{k}={v}" for k, v in mapping_items)
            body_parts_prefix = f"SoM elements: {mapping_text}"
        else:
            body_parts_prefix = ""
        delta_parts: list[str] = []
        if res.get("url_changed") is not None:
            delta_parts.append(f"url_changed={str(bool(res['url_changed'])).lower()}")
        if res.get("dom_mutated") is not None:
            delta_parts.append(f"dom_mutated={str(bool(res['dom_mutated'])).lower()}")
        if res.get("scroll_position") is not None:
            delta_parts.append(f"scroll_position={res['scroll_position']}%")
        if delta_parts:
            lines.append("Delta: " + ", ".join(delta_parts))
        body_parts: list[str] = []
        if body_parts_prefix:
            body_parts.append(body_parts_prefix)
        if res.get("screenshot_path"):
            lines.append(
                "Real screenshot: {path} ({width}x{height} px, {size} bytes, captured_at_ms={ts})".format(
                    path=res["screenshot_path"],
                    width=res.get("screenshot_width"),
                    height=res.get("screenshot_height"),
                    size=res.get("screenshot_bytes"),
                    ts=res.get("capture_timestamp_ms"),
                )
            )
            lines.append(
                "Verified viewport: {w}x{h} CSS px, DPR {dpr}; document {dw}x{dh}px, readyState={rs}".format(
                    w=res.get("viewport_width"),
                    h=res.get("viewport_height"),
                    dpr=res.get("device_pixel_ratio"),
                    dw=res.get("document_width"),
                    dh=res.get("document_height"),
                    rs=res.get("ready_state"),
                )
            )
        if res.get("active_modal"):
            body_parts.append(f"Active Modal/Overlay: {res['active_modal']}")
        if computed_report is not None:
            viewport = computed_report.viewport
            document = computed_report.document
            body_parts.append(
                "Live computed styles: {count} elements, viewport {vw}x{vh} (DPR {dpr}), "
                "document {dw}x{dh}px.".format(
                    count=computed_report.collected_count,
                    vw=viewport.get("inner_width"),
                    vh=viewport.get("inner_height"),
                    dpr=viewport.get("device_pixel_ratio"),
                    dw=document.get("scroll_width"),
                    dh=document.get("scroll_height"),
                )
            )
            if computed_report.issues:
                body_parts.append(
                    "Computed-style issues: " + "; ".join(computed_report.issues[:10])
                )
        elif res.get("text"):
            body_parts.append(str(res["text"]))
        if res.get("snapshot"):
            body_parts.append(str(res["snapshot"]))
        if res.get("console_errors"):
            errs = "; ".join(str(e) for e in res["console_errors"][:10])
            body_parts.append(f"Recent console errors: {errs}")
        if body_parts:
            lines.append("<untrusted_browser_content>")
            lines.extend(body_parts)
            lines.append("</untrusted_browser_content>")
        if vision_note:
            lines.insert(0, vision_note)
        output = "\n".join(lines) if lines else f"Completed browser action: {action}"
        metadata: dict[str, Any] = {
            "browser_result": res,
            "vision_fallback": bool(vision_note),
            "browser_outcome": outcome,
            "error_retryable": False,
        }
        if res.get("screenshot_path"):
            metadata.update(
                {
                    "screenshot_path": res.get("screenshot_path"),
                    "screenshot_width": res.get("screenshot_width"),
                    "screenshot_height": res.get("screenshot_height"),
                    "screenshot_bytes": res.get("screenshot_bytes"),
                    "capture_timestamp_ms": res.get("capture_timestamp_ms"),
                    "viewport_width": res.get("viewport_width"),
                    "viewport_height": res.get("viewport_height"),
                    "device_pixel_ratio": res.get("device_pixel_ratio"),
                }
            )
        if computed_report is not None:
            metadata["computed_styles"] = computed_report.to_dict()
            metadata["visual_payload"] = visual_payload
        return ToolResult.success_result(output, metadata=metadata)

    def _supports_vision(self) -> bool:
        try:
            return bool(self.config.model_capabilities.supports_vision)
        except Exception:
            return True
