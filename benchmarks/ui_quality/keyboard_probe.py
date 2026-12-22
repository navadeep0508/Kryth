"""Genuine keyboard evidence for a refined page inside the child WebView2.

The app shell and the page under test are two WebView2 controls in one Tauri
window. CDP is attached to the shell, so ``Input.dispatchKeyEvent`` and the
app's ``press_key`` action cannot drive the page under test. This probe sends
**real** keyboard input with Win32 ``SendInput`` to the page's
``Chrome_RenderWidgetHostHWND``, then reads ``document.activeElement`` back
from the page.

The page records every ``keydown`` with ``event.isTrusted``; a trusted event
is hardware-level input, so the evidence cannot come from a synthetic
``KeyboardEvent``.

What it tests, per page:

* sequential Tab order and Shift+Tab (backwards) order;
* Enter and Space activation of a button;
* the visible focus indicator (``:focus-visible`` plus computed outline);
* Escape with the navigation drawer open;
* focus return after the drawer closes.

Usage:
    python benchmarks/ui_quality/keyboard_probe.py \
        --case devtool_dashboard \
        --html benchmarks/ui_quality/cases/devtool_dashboard/refined.html
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
from ctypes import wintypes
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.live_desktop_capture import (  # noqa: E402
    build_invoke_js,
    serve,
    wait_for_target,
)
from benchmarks.ui_quality.run_isolation import (  # noqa: E402
    ArtifactError,
    CaseLock,
    allocate_run_dir,
    assert_not_frozen,
    sha256_file,
    write_json_atomic,
)
from agent.harness.visual_capture import verify_screenshot_file  # noqa: E402

EVIDENCE_ROOT = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase32"
LOCK_ROOT = ROOT / "benchmarks" / "ui_quality" / ".locks"

VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_ESCAPE = 0x1B
VK_SPACE = 0x20

INPUT_KEYBOARD = 1
INPUT_MOUSE = 0
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_MOVE = 0x0001


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


class WinInput:
    """Win32 input: window lookup, focus, and real key/mouse events."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("SendInput keyboard evidence needs Windows.")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user32.SendInput.argtypes = [
            ctypes.c_uint,
            ctypes.POINTER(_INPUT),
            ctypes.c_int,
        ]
        self.user32.SendInput.restype = ctypes.c_uint

    # -- lookup ----------------------------------------------------------
    @staticmethod
    def _text(hwnd: int) -> str:
        n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    @staticmethod
    def _class(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    @staticmethod
    def _pid(hwnd: int) -> int:
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def find_app_window(self) -> int:
        found: list[int] = []
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd, _lparam):
            if ctypes.windll.user32.IsWindowVisible(hwnd) and self._class(hwnd) == "Tauri Window":
                if self._text(hwnd) == "KRYTH":
                    found.append(hwnd)
            return True

        self.user32.EnumWindows(proc(visit), 0)
        if not found:
            raise RuntimeError("No visible 'KRYTH' Tauri Window found.")
        return found[0]

    def render_hwnds(self, app_hwnd: int) -> list[int]:
        """Chromium render-host windows under the app window, in z-order."""
        out: list[int] = []
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd, _lparam):
            if self._class(hwnd) == "Chrome_RenderWidgetHostHWND":
                out.append(hwnd)
            return True

        self.user32.EnumChildWindows(app_hwnd, proc(visit), 0)
        return out

    # -- focus -----------------------------------------------------------
    def focus(self, app_hwnd: int, target: int) -> dict[str, Any]:
        current = self.kernel32.GetCurrentThreadId()
        foreground_before = self.user32.GetForegroundWindow()
        self.user32.ShowWindow(app_hwnd, 9)  # SW_RESTORE
        fg_thread = self.user32.GetWindowThreadProcessId(foreground_before, None)
        if fg_thread and fg_thread != current:
            self.user32.AttachThreadInput(current, fg_thread, True)
        raised = bool(self.user32.SetForegroundWindow(app_hwnd))
        if fg_thread and fg_thread != current:
            self.user32.AttachThreadInput(current, fg_thread, False)

        target_thread = self.user32.GetWindowThreadProcessId(app_hwnd, None)
        attached = False
        if target_thread and target_thread != current:
            attached = bool(self.user32.AttachThreadInput(current, target_thread, True))
        self.user32.SetFocus(target)
        if attached:
            self.user32.AttachThreadInput(current, target_thread, False)
        time.sleep(0.2)
        return {
            "foreground_before": int(foreground_before or 0),
            "set_foreground_returned": raised,
            "foreground_is_app": int(self.user32.GetForegroundWindow() or 0) == app_hwnd,
            "set_focus_target": int(target),
            "get_focus_matches": int(self.user32.GetFocus() or 0) == int(target),
        }

    def click_at(self, screen_x: int, screen_y: int) -> dict[str, Any]:
        """One real left click at a screen point (used only to give the pane focus)."""
        point = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(point))
        saved = (point.x, point.y)
        metrics_x = self.user32.GetSystemMetrics(0)
        metrics_y = self.user32.GetSystemMetrics(1)
        abs_x = int(screen_x * 65535 / max(1, metrics_x - 1))
        abs_y = int(screen_y * 65535 / max(1, metrics_y - 1))
        events = [
            _INPUT(INPUT_MOUSE, _INPUTUNION(mi=_MOUSEINPUT(abs_x, abs_y, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0))),
            _INPUT(INPUT_MOUSE, _INPUTUNION(mi=_MOUSEINPUT(abs_x, abs_y, 0, MOUSEEVENTF_LEFTDOWN, 0, 0))),
            _INPUT(INPUT_MOUSE, _INPUTUNION(mi=_MOUSEINPUT(abs_x, abs_y, 0, MOUSEEVENTF_LEFTUP, 0, 0))),
        ]
        sent = self._send(events)
        self.user32.SetCursorPos(saved[0], saved[1])
        return {"sent": sent, "cursor_restored": saved}

    # -- keys ------------------------------------------------------------
    def _send(self, events: list[_INPUT]) -> int:
        array = (_INPUT * len(events))(*events)
        return int(self.user32.SendInput(len(events), array, ctypes.sizeof(_INPUT)))

    def _key_down_up(self, vk: int, *, extended: bool = False) -> float:
        flags = KEYEVENTF_EXTENDEDKEY if extended else 0
        scan = int(self.user32.MapVirtualKeyW(vk, 0))
        down = _INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=_KEYBDINPUT(vk, scan, flags, 0, 0)))
        up = _INPUT(
            INPUT_KEYBOARD,
            _INPUTUNION(ki=_KEYBDINPUT(vk, scan, flags | KEYEVENTF_KEYUP, 0, 0)),
        )
        started = time.perf_counter()
        self._send([down, up])
        return round(time.perf_counter() - started, 4)

    def press(self, name: str) -> dict[str, Any]:
        """Press one named key, with Shift held when the name says so."""
        vk = {
            "Tab": VK_TAB,
            "Shift+Tab": VK_TAB,
            "Enter": VK_RETURN,
            "Space": VK_SPACE,
            "Escape": VK_ESCAPE,
        }[name]
        shift = name.startswith("Shift+")
        if shift:
            scan = int(self.user32.MapVirtualKeyW(VK_SHIFT, 0))
            down = _INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=_KEYBDINPUT(VK_SHIFT, scan, 0, 0, 0)))
            self._send([down])
        took = self._key_down_up(vk)
        if shift:
            scan = int(self.user32.MapVirtualKeyW(VK_SHIFT, 0))
            up = _INPUT(
                INPUT_KEYBOARD,
                _INPUTUNION(ki=_KEYBDINPUT(VK_SHIFT, scan, KEYEVENTF_KEYUP, 0, 0)),
            )
            self._send([up])
        return {"key": name, "send_input_seconds": took}


# -- page-side scripts ------------------------------------------------------

SCRIPT_ARM = r"""
return (() => {
  window.__krythKeys = [];
  if (!window.__krythKeyListener) {
    window.__krythKeyListener = (e) => {
      window.__krythKeys.push({
        key: e.key, code: e.code, trusted: e.isTrusted,
        repeat: e.repeat, target: (e.target.id || e.target.className || e.target.tagName || '').toString().slice(0, 60)
      });
    };
    document.addEventListener('keydown', window.__krythKeyListener, true);
  }
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  return { armed: true, has_focus: document.hasFocus(), active: document.activeElement ? document.activeElement.tagName : null };
})();
"""

SCRIPT_ACTIVE = r"""
return (() => {
  const el = document.activeElement;
  const base = {
    has_focus: document.hasFocus(),
    keydown_count: window.__krythKeys ? window.__krythKeys.length : 0,
    scroll_y: Math.round(window.scrollY),
  };
  if (!el || el === document.body) return { ...base, body: true };
  const s = window.getComputedStyle(el);
  const r = el.getBoundingClientRect();
  const ow = parseFloat(s.outlineWidth) || 0;
  return {
    ...base,
    tag: el.tagName.toLowerCase(),
    id: el.id || '',
    cls: (el.className || '').toString().slice(0, 60),
    label: (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40),
    focus_visible: el.matches(':focus-visible'),
    outline: s.outlineStyle !== 'none' && ow > 0 ? `${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}` : 'none',
    shadow: s.boxShadow === 'none' ? 'none' : s.boxShadow.slice(0, 80),
    rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) },
    in_viewport: r.top < window.innerHeight && r.bottom > 0 && r.left < window.innerWidth && r.right > 0
  };
})();
"""

SCRIPT_FIND_TOGGLE = r"""
return (() => {
  const vis = (el) => {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && r.width > 4 && r.height > 4;
  };
  const candidates = [...document.querySelectorAll('[aria-expanded]')].filter(vis);
  const el = candidates[0];
  if (!el) return { found: false };
  el.setAttribute('data-kryth-kbd', 'toggle');
  const r = el.getBoundingClientRect();
  return {
    found: true,
    tag: el.tagName.toLowerCase(),
    id: el.id || '',
    label: (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 40),
    aria_expanded: el.getAttribute('aria-expanded'),
    rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) }
  };
})();
"""

SCRIPT_TOGGLE_STATE = r"""
return (() => {
  const el = document.querySelector('[data-kryth-kbd="toggle"]');
  const active = document.activeElement;
  const panel = document.querySelector('nav, .nav-menu, [class*="sidebar" i]');
  const pr = panel ? panel.getBoundingClientRect() : null;
  return {
    aria_expanded: el ? el.getAttribute('aria-expanded') : null,
    active_is_toggle: Boolean(el && active === el),
    active_tag: active ? active.tagName.toLowerCase() : null,
    active_label: active ? (active.getAttribute('aria-label') || active.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40) : '',
    panel_onscreen: pr ? (pr.width > 4 && pr.height > 4 && pr.right > 1 && pr.left < window.innerWidth - 1 && pr.bottom > 1 && pr.top < window.innerHeight - 1) : null,
    panel_rect: pr ? { x: Math.round(pr.x), width: Math.round(pr.width) } : null
  };
})();
"""

SCRIPT_KEYS = r"""
return (() => ({ keys: window.__krythKeys || [] }))();
"""


class CaseProbe:
    def __init__(self, cdp: Any, win: WinInput, app_hwnd: int, page_url: str, out_dir: Path, case: str):
        self.cdp = cdp
        self.win = win
        self.app_hwnd = app_hwnd
        self.page_url = page_url
        self.out_dir = out_dir
        self.case = case
        self.problems: list[str] = []
        self.pane_hwnd: int | None = None
        self.shot_index = 0
        self.last_eval_error: str | None = None

    async def invoke(self, command: str, args: dict[str, Any]) -> Any:
        return await self.cdp.evaluate(build_invoke_js(command, args))

    async def eval(self, script: str) -> Any:
        """Run one script in the page and parse its JSON answer.

        The app's evaluate command occasionally answers with no text while the
        child webview is busy, so the read is retried a few times instead of
        recording a gap.
        """
        text = None
        for _ in range(3):
            result = await self.invoke("browser_action", {"action": "evaluate", "params": {"script": script}})
            text = (result or {}).get("text") if isinstance(result, dict) else None
            if text:
                break
            await asyncio.sleep(0.2)
        if not text:
            self.last_eval_error = str((result or {}).get("error"))[:200] if isinstance(result, dict) else "no result"
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"_unparsed": text[:400]}

    async def screenshot(self, name: str, width: int, height: int) -> dict[str, Any]:
        capture = await self.invoke(
            "browser_action",
            {"action": "capture_screenshot", "params": {"expected_width": width, "expected_height": height}},
        )
        if not isinstance(capture, dict) or not capture.get("screenshot_path"):
            self.problems.append(f"{name}: no screenshot_path returned")
            return {"ok": False}
        target = self.out_dir / f"{name}.png"
        shutil.copyfile(capture["screenshot_path"], target)
        dpr = float(capture.get("device_pixel_ratio") or 1.0)
        check = verify_screenshot_file(target, expected_width=width, expected_height=height, device_pixel_ratio=dpr, tolerance_px=1)
        payload = {**check.to_dict(), "path": target.name, "sha256": sha256_file(target)}
        if not check.ok:
            self.problems.append(f"{name}: {(check.problems or ['capture not ok'])[0]}")
        return payload

    async def open_page(self, width: int, height: int) -> dict[str, Any]:
        known = set(self.win.render_hwnds(self.app_hwnd))
        tab_id = f"kbd-{self.case}"[:40]
        await self.invoke(
            "browser_open",
            {
                "tabId": tab_id,
                "url": self.page_url,
                "x": 0,
                "y": 0,
                "width": width,
                "height": height,
                "incognito": False,
            },
        )
        state: dict[str, Any] = {}
        deadline = asyncio.get_running_loop().time() + 25
        while asyncio.get_running_loop().time() < deadline:
            state = await self.invoke("browser_action", {"action": "read_state", "params": {}})
            if isinstance(state, dict) and state.get("ok") and state.get("ready_state") == "complete":
                break
            await asyncio.sleep(0.4)
        await asyncio.sleep(0.6)
        new = [hwnd for hwnd in self.win.render_hwnds(self.app_hwnd) if hwnd not in known]
        self.pane_hwnd = new[0] if new else None
        return {
            "tab_id": tab_id,
            "live_viewport": {"width": state.get("viewport_width"), "height": state.get("viewport_height")},
            "pane_hwnd_found": self.pane_hwnd,
            "render_hwnds_before": sorted(known),
            "render_hwnds_after": sorted(self.win.render_hwnds(self.app_hwnd)),
        }

    def pane_rect(self) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        self.win.user32.GetWindowRect(self.pane_hwnd, ctypes.byref(r))
        return (r.left, r.top, r.right, r.bottom)

    def click_into_pane(self) -> dict[str, Any]:
        """One real click on empty padding near the top-left of the page.

        ``SetForegroundWindow`` plus ``SetFocus`` does not move keyboard focus
        into the child WebView2 from another process (measured: ``GetFocus``
        never matched and no key reached the page). A real click is the
        smallest input that gives Chromium the focus, so the probe uses it.
        """
        left, top, _right, _bottom = self.pane_rect()
        return self.win.click_at(left + 8, top + 8)

    def grab_keyboard(self) -> dict[str, Any]:
        if self.pane_hwnd is None:
            raise RuntimeError("The page WebView2 render window was not found; cannot send real keys.")
        info = self.win.focus(self.app_hwnd, self.pane_hwnd)
        time.sleep(0.25)
        return info

    async def ensure_focus(self) -> dict[str, Any]:
        """Make the page hold keyboard focus, clicking it when it does not."""
        attempts: list[dict[str, Any]] = []
        for _ in range(3):
            active = await self.eval(SCRIPT_ACTIVE)
            if (active or {}).get("has_focus"):
                return {"focused": True, "attempts": attempts}
            focus = self.grab_keyboard()
            await asyncio.sleep(0.15)
            active = await self.eval(SCRIPT_ACTIVE)
            if (active or {}).get("has_focus"):
                attempts.append({"method": "set_foreground+set_focus", "focus": focus})
                return {"focused": True, "attempts": attempts}
            click = self.click_into_pane()
            await asyncio.sleep(0.3)
            active = await self.eval(SCRIPT_ACTIVE)
            attempts.append({"method": "real-click", "focus": focus, "click": click, "has_focus": bool((active or {}).get("has_focus"))})
            if (active or {}).get("has_focus"):
                return {"focused": True, "attempts": attempts}
        return {"focused": False, "attempts": attempts}

    async def step(self, name: str, screenshot: tuple[int, int] | None = None) -> dict[str, Any]:
        """Re-focus the page pane, send one real key, then read the DOM back.

        The pane is re-focused before every press because the app can take
        keyboard focus back between steps (its own commands run in the shell
        webview). The DOM's `activeElement` survives that, so the traversal
        still continues from the last focused element.
        """
        before = await self.eval(SCRIPT_ACTIVE)
        if not (before or {}).get("has_focus"):
            await self.ensure_focus()
        press = self.win.press(name)
        await asyncio.sleep(0.28)
        active = await self.eval(SCRIPT_ACTIVE)
        delivered = (active or {}).get("keydown_count", 0) > (before or {}).get("keydown_count", 0)
        record: dict[str, Any] = {"action": press, "active": active, "delivered": delivered}
        if active is None:
            record["eval_error"] = self.last_eval_error
        if screenshot is not None:
            self.shot_index += 1
            record["screenshot"] = await self.screenshot(
                f"{self.case}_kbd_step{self.shot_index}", *screenshot
            )
        return record


async def run(
    case: str,
    page_file: Path,
    out_dir: Path,
    debug_port: int,
    width: int,
    height: int,
    screenshot_at: int = -1,
) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    target = wait_for_target(debug_port)
    ws_url = target.get("webSocketDebuggerUrl")
    if not ws_url:
        raise RuntimeError("WebView2 target has no webSocketDebuggerUrl.")

    win = WinInput()
    app_hwnd = win.find_app_window()
    httpd, base_url = serve(page_file.parent)
    page_url = f"{base_url}/{page_file.name}"
    report: dict[str, Any] = {
        "case": case,
        "html": str(page_file),
        "html_sha256": sha256_file(page_file),
        "page_url": page_url,
        "input_method": "Win32 SendInput to the child WebView2 render HWND",
        "requested_viewport": {"width": width, "height": height},
        "app_hwnd": int(app_hwnd),
        "problems": [],
    }
    try:
        async with connect(ws_url, max_size=None, open_timeout=20) as ws:
            from benchmarks.ui_quality.live_desktop_capture import Cdp

            cdp = Cdp(ws, target["id"])
            await cdp.send("Runtime.enable")
            probe = CaseProbe(cdp, win, app_hwnd, page_url, out_dir, case)
            report["page"] = await probe.open_page(width, height)
            report["focus_grab"] = probe.grab_keyboard()

            armed = await probe.eval(SCRIPT_ARM)
            report["armed"] = armed
            if not (armed or {}).get("has_focus"):
                # Focus with one real click inside the pane, then re-arm.
                r = wintypes.RECT()
                win.user32.GetWindowRect(probe.pane_hwnd, ctypes.byref(r))
                click = win.click_at((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                await asyncio.sleep(0.3)
                report["focus_click"] = click
                report["armed_after_click"] = await probe.eval(SCRIPT_ARM)

            forward: list[dict[str, Any]] = []
            for index in range(8):
                record = await probe.step(
                    "Tab", screenshot=(width, height) if index in {0, screenshot_at} else None
                )
                record["index"] = index
                forward.append(record)
                if not record.get("delivered"):
                    probe.problems.append(f"Tab press {index}: the key was not delivered to the page")
            report["tab_forward"] = forward
            report["tab_order"] = [
                {
                    "index": item["index"],
                    # `body` means the browser moved focus out of the page
                    # (into its own chrome) after the last focusable element.
                    "tag": "BODY" if (item.get("active") or {}).get("body") else (item.get("active") or {}).get("tag"),
                    "id": (item.get("active") or {}).get("id"),
                    "label": (item.get("active") or {}).get("label"),
                    "focus_visible": (item.get("active") or {}).get("focus_visible"),
                    "outline": (item.get("active") or {}).get("outline"),
                }
                for item in forward
            ]

            report["focus_after_tabs_screenshot"] = await probe.screenshot(
                f"{case}_kbd_focus_after_tabs", width, height
            )
            backward: list[dict[str, Any]] = []
            for index in range(2):
                record = await probe.step("Shift+Tab", screenshot=(width, height) if index == 0 else None)
                record["index"] = index
                backward.append(record)
            report["shift_tab"] = [
                {
                    "index": item["index"],
                    "tag": "BODY" if (item.get("active") or {}).get("body") else (item.get("active") or {}).get("tag"),
                    "label": (item.get("active") or {}).get("label"),
                    "focus_visible": (item.get("active") or {}).get("focus_visible"),
                }
                for item in backward
            ]

            # Reach the drawer toggle with real Tab presses only.
            toggle = await probe.eval(SCRIPT_FIND_TOGGLE)
            report["toggle"] = toggle
            presses: list[dict[str, Any]] = []
            reached = False
            if (toggle or {}).get("found"):
                for _ in range(40):
                    active = await probe.eval(SCRIPT_ACTIVE)
                    if (active or {}).get("id") and active.get("id") == (toggle or {}).get("id"):
                        reached = True
                        break
                    if (active or {}).get("label") == (toggle or {}).get("label") and (active or {}).get("tag") == "button":
                        reached = True
                        break
                    presses.append(await probe.step("Tab"))
                report["tab_to_toggle_presses"] = len(presses)
                report["toggle_reached_by_keyboard"] = reached
                if not reached:
                    probe.problems.append("the drawer toggle could not be reached by Tab")

            if reached:
                before = await probe.eval(SCRIPT_TOGGLE_STATE)
                enter_step = await probe.step("Enter")
                await asyncio.sleep(0.45)
                opened = await probe.eval(SCRIPT_TOGGLE_STATE)
                shot_open = await probe.screenshot(f"{case}_kbd_drawer_open_enter", width, height)
                report["drawer_enter"] = {
                    "state_before": before,
                    "key": enter_step["action"],
                    "state_after": opened,
                    "screenshot": shot_open,
                }

                escape_step = await probe.step("Escape")
                await asyncio.sleep(0.45)
                after_escape = await probe.eval(SCRIPT_TOGGLE_STATE)
                shot_escape = await probe.screenshot(f"{case}_kbd_after_escape", width, height)
                report["drawer_escape"] = {
                    "key": escape_step["action"],
                    "state_after": after_escape,
                    "closed": (after_escape or {}).get("aria_expanded") == "false"
                    and not (after_escape or {}).get("panel_onscreen"),
                    "screenshot": shot_escape,
                }

                # Close with Enter and check where focus goes.
                close_step = await probe.step("Enter")
                await asyncio.sleep(0.45)
                after_close = await probe.eval(SCRIPT_TOGGLE_STATE)
                report["drawer_close_by_enter"] = {
                    "key": close_step["action"],
                    "state_after": after_close,
                    "focus_returned_to_toggle": bool((after_close or {}).get("active_is_toggle")),
                }

                space_step = await probe.step("Space")
                await asyncio.sleep(0.45)
                after_space = await probe.eval(SCRIPT_TOGGLE_STATE)
                report["drawer_space"] = {
                    "key": space_step["action"],
                    "state_after": after_space,
                    "activated": (after_space or {}).get("aria_expanded") == "true",
                }
                shot_space = await probe.screenshot(f"{case}_kbd_after_space", width, height)
                report["drawer_space"]["screenshot"] = shot_space
                if (after_space or {}).get("aria_expanded") == "true":
                    await probe.step("Escape")
                    await asyncio.sleep(0.4)

            keys = await probe.eval(SCRIPT_KEYS)
            recorded = (keys or {}).get("keys") or []
            report["keydown_log"] = recorded[:60]
            report["keydown_count"] = len(recorded)
            report["all_keys_trusted"] = bool(recorded) and all(item.get("trusted") for item in recorded)
            report["trusted_key_count"] = sum(1 for item in recorded if item.get("trusted"))
            report["problems"] = probe.problems
            try:
                await probe.invoke("browser_close_tab", {"tabId": f"kbd-{case}"[:40]})
            except Exception:  # noqa: BLE001 - cleanup only
                pass
    finally:
        httpd.shutdown()
        httpd.server_close()
    report["complete"] = not report["problems"]
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--width", type=int, default=900)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument(
        "--screenshot-at",
        type=int,
        default=-1,
        help="Also capture a PNG after this zero-based Tab press (default: only the first).",
    )
    args = parser.parse_args()

    if sys.platform != "win32":
        print("This probe needs Windows (Win32 SendInput).", file=sys.stderr)
        return 2
    page_file = args.html.resolve()
    if not page_file.is_file():
        print(f"HTML file does not exist: {page_file}", file=sys.stderr)
        return 2
    if args.out_dir is not None:
        out_dir = args.out_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = allocate_run_dir(EVIDENCE_ROOT / "keyboard", args.case, "refined")
    assert_not_frozen(out_dir)

    try:
        with CaseLock(LOCK_ROOT, args.case, "keyboard"):
            report = asyncio.run(
                run(
                    args.case,
                    page_file,
                    out_dir,
                    args.debug_port,
                    args.width,
                    args.height,
                    args.screenshot_at,
                )
            )
    except ArtifactError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    report["html_sha256_after"] = sha256_file(page_file)
    report["html_unchanged"] = report["html_sha256_after"] == report["html_sha256"]
    report["run_dir"] = str(out_dir)
    write_json_atomic(out_dir / f"{args.case}_keyboard_probe.json", report)
    print(
        json.dumps(
            {
                "case": args.case,
                "tab_order": report.get("tab_order"),
                "shift_tab": report.get("shift_tab"),
                "all_keys_trusted": report.get("all_keys_trusted"),
                "keydown_count": report.get("keydown_count"),
                "drawer_enter": (report.get("drawer_enter") or {}).get("state_after"),
                "drawer_escape": (report.get("drawer_escape") or {}).get("state_after"),
                "drawer_space": (report.get("drawer_space") or {}).get("state_after"),
                "problems": report.get("problems"),
            },
            indent=2,
        )
    )
    print(f"\nrun dir: {out_dir}")
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
