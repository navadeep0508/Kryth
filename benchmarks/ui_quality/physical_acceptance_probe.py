"""Final acceptance probe: real mouse selection + real Windows clipboard.

This probe drives the running KRYTH desktop app with Win32 ``SendInput`` only
for the interactions that must be physical:

* moving the mouse over an element in the child WebView2 to show the hover box;
* clicking the element to select it;
* clicking the inspector Copy control.

It reads the app's own state through the workspace store, reads the page's own
DOM state through the app's ``browser_action`` command, and reads the real
Windows clipboard with the Win32 clipboard API. Each copy is also pasted into
Notepad (a separate Windows application) and the saved file is compared.

Usage, with the fixture dev server on 5199 and the app on debug port 9333:

    .venv/Scripts/python.exe benchmarks/ui_quality/physical_acceptance_probe.py \
        --url http://127.0.0.1:5199/ --name physical
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.keyboard_probe import WinInput  # noqa: E402
from benchmarks.ui_quality.live_desktop_capture import (  # noqa: E402
    Cdp,
    build_invoke_js,
    wait_for_target,
)
from benchmarks.ui_quality.visual_select_probe import (  # noqa: E402
    Page,
    grab_app,
    move_to,
    pick_pane_hwnd,
    poll,
    select_with_real_mouse,
    window_rect,
)

TAB_ID = "tab-1"
WORKSPACE = ROOT / "apps" / "desktop"
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "visual_source_intelligence"
CF_UNICODETEXT = 13

STORE_JS = """
(async () => {
  const mod = await import('/src/store/workspaceStore.ts');
  const s = mod.useWorkspaceStore.getState();
  const tab = s.openTabs.find((t) => t.path === s.activeTabPath) || null;
  return {
    visualMode: s.visualMode,
    browserPaused: s.browserPaused,
    activeTabPath: s.activeTabPath,
    activeContent: tab ? tab.content : null,
    selected: s.selectedElement
      ? {
          id: s.selectedElement.identity.id,
          tag: s.selectedElement.identity.tag,
          classes: s.selectedElement.identity.classes,
          selector: s.selectedElement.identity.selector,
          rect: s.selectedElement.layout.rect,
          source: s.selectedElement.source,
          rawCssCount: (s.selectedElement.css_sources || []).length,
        }
      : null,
    resolutions: (s.cssSourceResolutions['tab-1'] || []).map((r) => ({
      selector: r.selector,
      status: r.status,
      sourceType: r.sourceType,
      media: r.media,
      resolvedFile: r.resolvedFile,
      resolvedLine: r.resolvedLine,
      resolvedColumn: r.resolvedColumn,
      reason: r.reason,
    })),
  };
})()
"""

# Listen once for real pointer moves in whichever webview owns this script.
ARM_MOVES_JS = """
(() => {
  window.__krythProbeMoves = [];
  if (!window.__krythProbeMoveListener) {
    window.__krythProbeMoveListener = (e) => {
      window.__krythProbeMoves.push({ x: e.clientX, y: e.clientY, trusted: e.isTrusted });
      if (window.__krythProbeMoves.length > 40) window.__krythProbeMoves.shift();
    };
    window.addEventListener('pointermove', window.__krythProbeMoveListener, true);
  }
  return { armed: true, innerWidth: window.innerWidth, innerHeight: window.innerHeight };
})()
"""

LAST_MOVE_JS = """
JSON.stringify((() => {
  const list = window.__krythProbeMoves || [];
  return list.length ? list[list.length - 1] : null;
})())
"""


def parse_last_move(value: Any) -> dict[str, Any] | None:
    """Accept the parsed object from the shell and the JSON text from the page."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def glide(win: WinInput, x: int, y: int, steps: int = 12) -> None:
    """Move the real cursor in small steps.

    A single absolute jump produces no ``pointermove`` inside WebView2 (measured
    while building this probe), while a short sequence of small moves does.
    Steps of at most 40 px keep the movement realistic.
    """
    point = wintypes.POINT()
    win.user32.GetCursorPos(ctypes.byref(point))
    start_x, start_y = point.x, point.y
    dx, dy = x - start_x, y - start_y
    span = max(abs(dx), abs(dy))
    count = max(6, min(steps, span // 40 + 1))
    for index in range(1, count + 1):
        move_to(win, start_x + int(dx * index / count), start_y + int(dy * index / count))
        time.sleep(0.02)


def jiggle(win: WinInput, x: int, y: int) -> None:
    """Two tiny moves make the target webview emit a pointermove.

    Entering a WebView2 with one move only yields pointerover; the move that
    follows it is what the page's hover handler sees.
    """
    for dx, dy in ((-80, -40), (-52, -26), (-30, -15), (-16, -8), (-6, -3), (3, 3), (0, 0)):
        move_to(win, x + dx, y + dy)
        time.sleep(0.03)
    time.sleep(0.08)


def set_topmost(win: WinInput, hwnd: int, topmost: bool) -> bool:
    """Raise the app above other windows without stealing click routing.

    Windows refuses ``SetForegroundWindow`` from a background process, but a
    topmost window still receives the real mouse input sent to its pixels. The
    caller removes the topmost flag when the probe ends.
    """
    user32 = win.user32
    user32.SetWindowPos.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = ctypes.c_bool
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    insert_after = -1 if topmost else -2  # HWND_TOPMOST / HWND_NOTOPMOST
    flags = 0x0001 | 0x0002 | 0x0040  # NOSIZE | NOMOVE | SHOWWINDOW
    return bool(
        user32.SetWindowPos(
            ctypes.c_void_p(hwnd), ctypes.c_void_p(insert_after), 0, 0, 0, 0, flags
        )
    )


def read_clipboard() -> str | None:
    """Read the real Windows clipboard as text."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.restype = ctypes.c_bool
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    for _ in range(20):
        if user32.OpenClipboard(None):
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return None
                pointer = kernel32.GlobalLock(handle)
                if not pointer:
                    return None
                try:
                    return ctypes.wstring_at(pointer)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.05)
    return None


def safe_grab(win: WinInput, app_hwnd: int, out_path: Path) -> dict[str, Any]:
    """Take an app screenshot; never crash the run when the window is hidden."""
    try:
        return grab_app(win, app_hwnd, out_path)
    except Exception as exc:  # noqa: BLE001 - evidence only
        return {"ok": False, "error": f"grab failed: {exc}"}





class Mapping:
    """Maps CSS client coordinates in one webview to screen pixels."""

    def __init__(self, left: float, top: float, scale: float, hwnd: int) -> None:
        self.left = left
        self.top = top
        self.scale = scale
        self.hwnd = hwnd

    def screen(self, x: float, y: float) -> tuple[int, int]:
        return (
            int(round(self.left + x * self.scale)),
            int(round(self.top + y * self.scale)),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "origin": {"x": round(self.left, 1), "y": round(self.top, 1)},
            "scale": round(self.scale, 4),
        }


class Probe:
    def __init__(self, main: Cdp, win: WinInput, app_hwnd: int, out_dir: Path) -> None:
        self.main = main
        self.win = win
        self.app_hwnd = app_hwnd
        self.out_dir = out_dir
        self.page = Page(main, out_dir)
        self.pane_hwnd: int | None = None
        self.shell_hwnd: int | None = None
        self.problems: list[str] = []
        self.calibration_log: list[dict[str, Any]] = []
        self.report: dict[str, Any] = {"steps": [], "problems": self.problems}

    def hwnd_mapping(self, hwnd: int | None) -> "Mapping | None":
        """Client (0,0) is the HWND corner; the app runs WebView2 at 100% zoom.

        A measured calibration of the shell returned origin (135.5, 57.2) and
        scale 0.9999 for the HWND rect (135, 57), so this is the same mapping
        without the fragile pointer sampling. Every action is still verified by
        its real effect: the hover box, the selection, or the mode toggle.
        """
        if not hwnd:
            return None
        left, top, right, bottom = self.rect_of(hwnd)
        if right - left < 50 or bottom - top < 50:
            return None
        return Mapping(float(left), float(top), 1.0, hwnd)

    def largest_webview(self) -> int | None:
        best: int | None = None
        best_area = 0
        for hwnd in self.win.render_hwnds(self.app_hwnd):
            if not self.win.user32.IsWindowVisible(hwnd):
                continue
            left, top, right, bottom = self.rect_of(hwnd)
            area = max(0, right - left) * max(0, bottom - top)
            if area > best_area:
                best = hwnd
                best_area = area
        return best

    def pane_mapping(self) -> "Mapping | None":
        """The child page is sized 1:1 with its HWND (measured 628x392 = 628x392)."""
        if not self.pane_hwnd:
            return None
        left, top, right, bottom = self.rect_of(self.pane_hwnd)
        if right - left < 50 or bottom - top < 50:
            return None
        return Mapping(float(left), float(top), 1.0, self.pane_hwnd)

    # -- app shell helpers -------------------------------------------------
    async def store(self) -> dict[str, Any]:
        value = await self.main.evaluate(STORE_JS)
        return value if isinstance(value, dict) else {}

    async def shell_eval(self, body: str) -> Any:
        return await self.main.evaluate(body)

    async def wait_selected(
        self, element_id: str, deadline_s: float = 25.0
    ) -> dict[str, Any]:
        """Wait for the physical click to reach the inspector and settle."""

        async def check() -> dict[str, Any] | None:
            state = await self.store()
            selected = state.get("selected") or {}
            if selected.get("id") != element_id:
                return None
            resolutions = state.get("resolutions") or []
            if not resolutions or len(resolutions) < int(selected.get("rawCssCount") or 0):
                return None
            # A row without a reason is still waiting for the resolver.
            if any(not row.get("reason") for row in resolutions):
                return None
            return state

        found = await poll(check, deadline_s=deadline_s, interval=0.4)
        return found or await self.store()

    def rect_of(self, hwnd: int) -> tuple[int, int, int, int]:
        return window_rect(self.win, hwnd)

    # -- calibration -------------------------------------------------------
    def point_hits(self, hwnd: int, x: float, y: float) -> bool:
        """True when the real window at this screen point is this webview."""
        user32 = self.win.user32
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = ctypes.c_void_p
        hit = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        return int(hit or 0) == int(hwnd)

    def exposed_points(self, hwnd: int) -> list[tuple[int, int]]:
        """Screen points that really hit this webview, not a sibling on top of it."""
        left, top, right, bottom = self.rect_of(hwnd)
        points: list[tuple[int, int]] = []
        for fy in (0.12, 0.3, 0.5, 0.7, 0.88):
            for fx in (0.06, 0.2, 0.4, 0.6, 0.8, 0.94):
                px = left + int((right - left) * fx)
                py = top + int((bottom - top) * fy)
                if self.point_hits(hwnd, px, py):
                    points.append((px, py))
        return points

    async def calibrate(
        self, hwnd: int, eval_fn: Callable[[str], Any], page_style: bool = False
    ) -> Mapping | None:
        # The shell `evaluate` takes an expression; the child page takes a
        # function body, so the same script needs both forms.
        arm_script = ("return " + ARM_MOVES_JS + ";") if page_style else ARM_MOVES_JS
        reset_script = (
            "window.__krythProbeMoves = []; return true;"
            if page_style
            else "(() => { window.__krythProbeMoves = []; return true; })()"
        )
        last_script = ("return " + LAST_MOVE_JS + ";") if page_style else LAST_MOVE_JS
        """Derive client -> screen mapping from real pointer moves."""
        left, top, right, bottom = self.rect_of(hwnd)
        if right - left < 40 or bottom - top < 40:
            return None
        points = self.exposed_points(hwnd)
        entry: dict[str, Any] = {"hwnd": hwnd, "rect": [left, top, right, bottom], "exposed": len(points)}
        self.calibration_log.append(entry)
        if len(points) < 3:
            entry["failed"] = "fewer than three exposed points"
            return None
        first = points[0]
        far = max(points, key=lambda p: (p[0] - first[0]) ** 2 + (p[1] - first[1]) ** 2)
        if abs(far[0] - first[0]) < 60:
            return None
        third = next(
            (p for p in points if abs(p[0] - first[0]) > 20 and abs(p[1] - first[1]) > 20),
            None,
        )
        if third is None:
            return None
        listener_script = (
            "return typeof window.__krythProbeMoveListener;"
            if page_style
            else "typeof window.__krythProbeMoveListener"
        )
        for _ in range(3):
            await eval_fn(arm_script)
            await eval_fn(reset_script)
            listener = await eval_fn(listener_script)
            entry["listener"] = listener
            if listener == "function":
                break
            await asyncio.sleep(0.4)
        stamp_script = (
            "window.__krythProbeStamp = performance.timeOrigin; return true;"
            if page_style
            else "(window.__krythProbeStamp = performance.timeOrigin, true)"
        )
        await eval_fn(stamp_script)
        stamp_read = (
            "return window.__krythProbeStamp ?? null;"
            if page_style
            else "window.__krythProbeStamp ?? null"
        )
        entry["page_stamp"] = await eval_fn(stamp_read)
        samples: list[tuple[int, int, dict[str, Any]]] = []
        for sx, sy in (first, far):
            glide(self.win, sx, sy)
            jiggle(self.win, sx, sy)
            await asyncio.sleep(0.3)
            raw_last = await eval_fn(last_script)
            last = parse_last_move(raw_last)
            if not last:
                count_script = (
                    "return (window.__krythProbeMoves||[]).length;"
                    if page_style
                    else "(window.__krythProbeMoves||[]).length"
                )
                entry["failed"] = f"no pointermove at screen {sx},{sy}"
                entry["last_raw"] = repr(raw_last)[:200]
                entry["move_count"] = await eval_fn(count_script)
                entry["page_stamp_after"] = await eval_fn(stamp_read)
                return None
            samples.append((sx, sy, last))
        entry["samples"] = [
            {"screen": [sx, sy], "client": [m.get("x"), m.get("y")]} for sx, sy, m in samples
        ]
        (sx1, sy1, m1), (sx2, _sy2, m2) = samples
        dx = sx2 - sx1
        if dx == 0:
            return None
        scale = (m2["x"] - m1["x"]) / dx
        if not scale or scale <= 0:
            entry["failed"] = "non-positive scale"
            return None
        origin_x = sx1 - m1["x"] / scale
        origin_y = sy1 - m1["y"] / scale
        # A third sample proves the model before it is used for clicks.
        check_x, check_y = third
        glide(self.win, check_x, check_y)
        jiggle(self.win, check_x, check_y)
        await asyncio.sleep(0.3)
        last = parse_last_move(await eval_fn(last_script))
        if not last:
            entry["failed"] = "no pointermove at the third sample"
            return None
        predicted_x = origin_x + last["x"] * scale
        predicted_y = origin_y + last["y"] * scale
        entry["check"] = {
            "screen": [check_x, check_y],
            "predicted": [round(predicted_x, 1), round(predicted_y, 1)],
        }
        if abs(predicted_x - check_x) > 3 or abs(predicted_y - check_y) > 3:
            entry["failed"] = "third sample mismatch"
            return None
        return Mapping(origin_x, origin_y, scale, hwnd)

    async def find_mapping(
        self,
        eval_fn: Callable[[str], Any],
        prefer: int | None = None,
        page_style: bool = False,
    ) -> Mapping | None:
        candidates: list[int] = []
        if prefer:
            candidates.append(prefer)
        candidates.extend(h for h in self.win.render_hwnds(self.app_hwnd) if h != prefer)
        only = bool(prefer)
        for hwnd in candidates:
            if not self.win.user32.IsWindowVisible(hwnd):
                continue
            if only and hwnd != prefer:
                # A page script only answers in its own webview.
                break
            mapping = await self.calibrate(hwnd, eval_fn, page_style)
            if mapping:
                return mapping
        return None

    # -- physical input ----------------------------------------------------
    async def hover(self, mapping: Mapping, x: float, y: float) -> dict[str, Any]:
        sx, sy = mapping.screen(x, y)
        glide(self.win, sx, sy)
        jiggle(self.win, sx, sy)
        await asyncio.sleep(0.35)
        return {"screen": {"x": sx, "y": sy}, "client": {"x": round(x, 1), "y": round(y, 1)}}

    async def click(self, mapping: Mapping, x: float, y: float) -> dict[str, Any]:
        sx, sy = mapping.screen(x, y)
        glide(self.win, sx, sy)
        jiggle(self.win, sx, sy)
        await asyncio.sleep(0.2)
        user32 = self.win.user32
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = ctypes.c_void_p
        hit = user32.WindowFromPoint(wintypes.POINT(sx, sy))
        sent = self.win.click_at(sx, sy)
        await asyncio.sleep(0.45)
        return {
            "screen": {"x": sx, "y": sy},
            "client": {"x": round(x, 1), "y": round(y, 1)},
            "sent": sent,
            "hit_hwnd": int(hit or 0),
        }

    # -- inspector helpers -------------------------------------------------
    async def control_rect(self, label: str) -> dict[str, Any] | None:
        return await self.shell_eval(
            """
            (() => {
              const label = %s;
              const b = document.querySelector(`button[aria-label="${label}"]`);
              if (!b) return null;
              b.scrollIntoView({ block: 'center', inline: 'center' });
              const r = b.getBoundingClientRect();
              return { x: r.x, y: r.y, w: r.width, h: r.height,
                       text: (b.textContent || '').trim(),
                       hit: (() => {
                         const h = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                         return h ? (h.getAttribute('aria-label') || h.tagName) : null;
                       })(),
                       inView: r.top >= 0 && r.left >= 0 && r.bottom <= window.innerHeight && r.right <= window.innerWidth };
            })()
            """
            % json.dumps(label)
        )

    async def control_text(self, label: str) -> str | None:
        return await self.shell_eval(
            """
            (() => {
              const b = document.querySelector('button[aria-label=' +
                JSON.stringify(%s) + ']');
              return b ? (b.textContent || '').trim() : null;
            })()
            """
            % json.dumps(label)
        )

    async def _text_is(self, label: str, expected: str) -> bool:
        return (await self.control_text(label)) == expected

    async def shell_zoom(
        self, rect: dict[str, Any] | None, out_path: Path, scale: int = 4
    ) -> dict[str, Any]:
        """Capture the app's own pixels around one control, enlarged.

        The rectangle comes from the control that was just clicked, so the crop
        holds the live feedback text. This is the app renderer's output, not a
        hand-drawn mock: it is the same DOM the user sees.
        """
        if not rect:
            return {"ok": False, "error": "no control rect"}
        pad = 14
        clip = {
            "x": max(0, rect["x"] - pad),
            "y": max(0, rect["y"] - pad),
            "width": rect["w"] + 2 * pad,
            "height": rect["h"] + 2 * pad,
            "scale": scale,
        }
        try:
            result = await self.main.send(
                "Page.captureScreenshot",
                {"format": "png", "clip": clip, "captureBeyondViewport": False},
            )
            data = result.get("data")
            if not data:
                return {"ok": False, "error": "no screenshot data"}
            out_path.write_bytes(base64.b64decode(data))
        except Exception as exc:  # noqa: BLE001 - evidence only
            return {"ok": False, "error": f"crop failed: {exc}"}
        return {
            "ok": True,
            "path": out_path.name,
            "clip": clip,
            "sha256": hashlib.sha256(out_path.read_bytes()).hexdigest(),
        }

    async def text_rect(self, text: str) -> dict[str, Any] | None:
        """Rect of the first toolbar button with this exact text."""
        return await self.shell_eval(
            """
            (() => {
              const want = %s;
              const b = [...document.querySelectorAll('button')]
                .find((x) => (x.textContent || '').trim() === want);
              if (!b) return null;
              b.scrollIntoView({ block: 'center', inline: 'center' });
              const r = b.getBoundingClientRect();
              return { x: r.x, y: r.y, w: r.width, h: r.height, text: want,
                       inView: r.top >= 0 && r.left >= 0 && r.bottom <= window.innerHeight };
            })()
            """
            % json.dumps(text)
        )

    async def click_rect(self, shell: "Mapping", rect: dict[str, Any], label: str) -> dict[str, Any]:
        click = await self.click(shell, rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2)
        return {"label": label, "rect": rect, "click": click}

    async def click_control(self, shell: Mapping, label: str) -> dict[str, Any]:
        """Physically click an inspector control and report its state changes."""
        rect = await self.control_rect(label)
        if not rect:
            return {"label": label, "found": False}
        # The toolbar can re-layout while the page loads; click the latest rect
        # and only when the point really belongs to this control.
        for _ in range(4):
            await asyncio.sleep(0.25)
            fresh = await self.control_rect(label)
            if fresh and fresh.get("hit") == label:
                rect = fresh
                break
        record: dict[str, Any] = {
            "label": label,
            "found": True,
            "rect": rect,
            "text_before": rect.get("text"),
        }
        click = await self.click(shell, rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2)
        record["click"] = click
        record["text_after"] = await self.control_text(label)
        return record

    # -- Notepad round trip ------------------------------------------------
    def find_notepad(self) -> int | None:
        user32 = self.win.user32
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user32.IsWindowVisible.restype = ctypes.c_bool
        user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        found: list[int] = []
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            if "notepad" in cls.value.lower() or "notepad" in title.value.lower():
                found.append(int(hwnd))
            return True

        user32.EnumWindows(proc(visit), 0)
        return found[0] if found else None

    async def find_notepad_async(self) -> int | None:
        return await asyncio.sleep(0, self.find_notepad())

    def send_ctrl_key(self, vk: int) -> None:
        from benchmarks.ui_quality.keyboard_probe import _INPUT, _INPUTUNION, _KEYBDINPUT

        scan_ctrl = int(self.win.user32.MapVirtualKeyW(0x11, 0))
        scan_key = int(self.win.user32.MapVirtualKeyW(vk, 0))
        keyup = 0x0002
        events = [
            _INPUT(1, _INPUTUNION(ki=_KEYBDINPUT(0x11, scan_ctrl, 0, 0, 0))),
            _INPUT(1, _INPUTUNION(ki=_KEYBDINPUT(vk, scan_key, 0, 0, 0))),
            _INPUT(1, _INPUTUNION(ki=_KEYBDINPUT(vk, scan_key, keyup, 0, 0))),
            _INPUT(1, _INPUTUNION(ki=_KEYBDINPUT(0x11, scan_ctrl, keyup, 0, 0))),
        ]
        self.win._send(events)

    async def notepad_paste(self, expected: str, tag: str) -> dict[str, Any]:
        """Paste the clipboard into Notepad, save, and compare the saved file."""
        record: dict[str, Any] = {"expected": expected, "ok": False}
        tmp = Path(tempfile.gettempdir()) / f"kryth_paste_{tag}.txt"
        tmp.write_text("", encoding="utf-8")
        proc = subprocess.Popen(["notepad.exe", str(tmp)])
        try:
            hwnd = await poll(self.find_notepad_async, deadline_s=15.0, interval=0.4)
            if not hwnd:
                record["error"] = "Notepad window not found"
                return record
            self.win.focus(hwnd, hwnd)
            await asyncio.sleep(0.5)
            self.send_ctrl_key(0x56)  # Ctrl+V
            await asyncio.sleep(0.6)
            self.send_ctrl_key(0x53)  # Ctrl+S
            await asyncio.sleep(1.0)
            pasted = tmp.read_text(encoding="utf-8")
            record["pasted"] = pasted
            record["ok"] = pasted.strip() == expected.strip() and bool(pasted.strip())
            record["notepad_pid"] = proc.pid
            record["file"] = str(tmp)
        finally:
            try:
                hwnd = self.find_notepad()
                if hwnd:
                    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                proc.terminate()
            except Exception:  # noqa: BLE001 - cleanup only
                proc.terminate()
            await asyncio.sleep(0.3)
        return record

    async def restore_focus(self) -> None:
        if self.pane_hwnd:
            self.win.focus(self.app_hwnd, self.pane_hwnd)
        else:
            self.win.user32.ShowWindow(self.app_hwnd, 9)
            self.win.user32.SetForegroundWindow(self.app_hwnd)
        await asyncio.sleep(0.3)


async def run(url: str, name: str, debug_port: int, out_dir: Path) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    out_dir.mkdir(parents=True, exist_ok=True)
    win = WinInput()
    app_hwnd = win.find_app_window()
    cursor = ctypes.wintypes.POINT()
    win.user32.GetCursorPos(ctypes.byref(cursor))
    saved_cursor = (cursor.x, cursor.y)

    target = wait_for_target(debug_port)
    report: dict[str, Any] = {
        "name": name,
        "fixture_url": url,
        "app_hwnd": int(app_hwnd),
        "input_method": "Win32 SendInput (physical mouse) + Win32 clipboard read",
        "steps": [],
        "problems": [],
    }
    try:
        async with connect(target["webSocketDebuggerUrl"], max_size=None, open_timeout=20) as ws:
            main = Cdp(ws, target["id"])
            await main.send("Runtime.enable")
            probe = Probe(main, win, app_hwnd, out_dir)

            ready = await poll(
                lambda: main.evaluate("typeof window.__TAURI_INTERNALS__ === 'object'"),
                deadline_s=120,
                interval=1.0,
            )
            report["tauri_ready"] = bool(ready)
            # The shell webview is parked off-screen until React paints the UI.
            report["ui_ready"] = bool(
                await poll(
                    lambda: main.evaluate(
                        "Boolean(document.querySelector('button[data-rail-item=\"true\"]'))"
                    ),
                    deadline_s=120,
                    interval=1.0,
                )
            )

            async def windows_ready() -> bool:
                hwnds = win.render_hwnds(app_hwnd)
                if not hwnds:
                    return False
                visible_on_screen = [
                    h for h in hwnds if window_rect(win, h)[0] > -10000
                ]
                return await asyncio.sleep(0, bool(visible_on_screen))

            report["windows_ready"] = bool(
                await poll(windows_ready, deadline_s=60.0, interval=1.0)
            )

            # Raise the real app above the other windows so the physical mouse
            # reaches it even when the user's foreground window covers it.
            report["focus"] = win.focus(app_hwnd, app_hwnd)
            await asyncio.sleep(0.4)
            report["topmost"] = set_topmost(win, app_hwnd, True)
            await asyncio.sleep(0.6)
            report["foreground_is_app"] = int(win.user32.GetForegroundWindow() or 0) == int(
                app_hwnd
            )
            report["window_state"] = {
                "visible": bool(win.user32.IsWindowVisible(app_hwnd)),
                "iconic": bool(win.user32.IsIconic(app_hwnd)),
                "rect": window_rect(win, app_hwnd),
            }

            # Open the fixture's workspace the same way the folder picker does,
            # so authored CSS files are inside the workspace root.
            report["workspace"] = await main.evaluate(
                """
                (async () => {
                  const mod = await import('/src/store/workspaceStore.ts');
                  mod.useWorkspaceStore.getState().setCwd(%s);
                  return mod.useWorkspaceStore.getState().cwd;
                })()
                """
                % json.dumps(str(WORKSPACE).replace("\\", "/"))
            )
            await asyncio.sleep(0.8)

            # Opening the workspace can switch the centre view away from the
            # browser; mount the Browser Preview tile again and wait for its bar.
            report["panel_mounted"] = False
            for _ in range(4):
                await main.evaluate(
                    """
                    (() => {
                      const btn = document.querySelector('button[aria-label="Browser Preview"][data-rail-item="true"]');
                      if (btn) btn.click();
                      return Boolean(btn);
                    })()
                    """
                )
                await asyncio.sleep(1.0)
                if await main.evaluate(
                    "Boolean(document.querySelector('input[placeholder=\"Search or enter URL\"]'))"
                ):
                    report["panel_mounted"] = True
                    break

            # Load the fixture in the real browser panel.
            await main.evaluate(BUILD_URL_JS % json.dumps(url))
            await asyncio.sleep(0.3)
            await main.evaluate(
                """
                (() => {
                  const open = [...document.querySelectorAll('button')]
                    .find((b) => (b.textContent || '').trim() === 'Open');
                  if (open) { open.click(); return true; }
                  return false;
                })()
                """
            )
            page_ready = await poll(probe.page.ready, deadline_s=45, interval=0.5)
            # Let the browser panel finish its bounds sync before any pointer
            # work; a late reload would wipe the probe's page listener.
            await asyncio.sleep(3.0)
            report["page_ready"] = bool(page_ready)
            report["page_url"] = (await probe.page.viewport()).get("url")
            if not page_ready or url.split("//")[-1].split("/")[0] not in str(report["page_url"]):
                report["problems"].append("the fixture page did not load in the browser panel")
                return report

            probe.pane_hwnd = await poll(
                lambda: asyncio.sleep(0, pick_pane_hwnd(win, app_hwnd)),
                deadline_s=15.0,
                interval=0.5,
            )
            report["page_pane_hwnd"] = probe.pane_hwnd
            report["render_hwnds"] = [
                {"hwnd": h, "rect": window_rect(win, h), "visible": bool(win.user32.IsWindowVisible(h))}
                for h in win.render_hwnds(app_hwnd)
            ]

            # ---- calibrate both webviews from real pointer moves ----
            # One real click hands pointer input to the page webview; without it
            # the freshly created child can stay inert to pointermoves until the
            # user's first click.
            if probe.pane_hwnd:
                left, top, right, bottom = window_rect(win, probe.pane_hwnd)
                if right - left > 60 and bottom - top > 60:
                    report["page_activation_click"] = win.click_at(left + 20, top + 20)
                    await asyncio.sleep(0.5)
            probe.shell_hwnd = probe.largest_webview()
            report["shell_hwnd"] = probe.shell_hwnd
            shell_map = probe.hwnd_mapping(probe.shell_hwnd) or await probe.find_mapping(
                main.evaluate
            )
            page_map = probe.pane_mapping()
            report["shell_mapping"] = shell_map.as_dict() if shell_map else None
            report["page_mapping"] = page_map.as_dict() if page_map else None
            report["calibration_log"] = probe.calibration_log
            if not shell_map or not page_map:
                report["problems"].append("could not map client points to screen pixels")
                return report

            # ---- 1. Selecting mode from a physical click ----
            # Start from a known state: a previous run can leave the mode on.
            if (await probe.store()).get("visualMode"):
                await probe.click_control(shell_map, "Toggle Visual Design Mode")
                await asyncio.sleep(1.0)
                report["mode_reset"] = (await probe.store()).get("visualMode")
            toggle = await probe.control_rect("Toggle Visual Design Mode")
            if not toggle:
                report["problems"].append("the Selecting control was not found")
                return report
            mode_before = await probe.store()
            report["selecting_toggle"] = await probe.click_control(
                shell_map, "Toggle Visual Design Mode"
            )
            await asyncio.sleep(1.2)
            mode_after = await probe.store()
            page_state = await probe.page.state()
            report["select_mode"] = {
                "visual_mode_before": mode_before.get("visualMode"),
                "visual_mode_after": mode_after.get("visualMode"),
                "installed": (page_state or {}).get("installed"),
                "has_overlay": (page_state or {}).get("hasOverlay"),
                "listener_count": (page_state or {}).get("listenerCount"),
            }
            if not (report["select_mode"]["visual_mode_after"] is True):
                report["problems"].append("clicking Selecting did not enable selection")
            if not report["select_mode"]["installed"]:
                report["problems"].append("the page did not install the selection listeners")

            # ---- workspace root, re-applied after the panel mounted ----
            # Authored CSS is only verified when the file is inside the open
            # workspace, so set the folder the picker would set and prove it.
            await main.evaluate(
                """
                (async () => {
                  const mod = await import('/src/store/workspaceStore.ts');
                  mod.useWorkspaceStore.getState().setCwd(%s);
                  return mod.useWorkspaceStore.getState().cwd;
                })()
                """
                % json.dumps(str(WORKSPACE).replace("\\", "/"))
            )
            await asyncio.sleep(0.6)
            report["workspace"] = await main.evaluate(
                """
                (async () => {
                  const mod = await import('/src/store/workspaceStore.ts');
                  const cwd = mod.useWorkspaceStore.getState().cwd;
                  let head = null;
                  let error = null;
                  try {
                    const text = await window.__TAURI_INTERNALS__.invoke('workspace_read_file', {
                      workspaceRoot: cwd,
                      filePath: cwd + '/fixtures/source_mapping/src/theme.css',
                    });
                    head = String(text).slice(0, 24);
                  } catch (err) {
                    error = String(err);
                  }
                  return { cwd, head, error };
                })()
                """
            )
            if not (report["workspace"] or {}).get("head"):
                report["problems"].append("the fixture workspace could not be read")

            # ---- 2. physical selection per element ----
            targets = [
                {
                    "selector": "#hero-title",
                    "tag": "h1",
                    "jsx": "Hero.tsx:6:7",
                    "css": None,
                },
                {
                    "selector": "#hero-badge",
                    "tag": "span",
                    "jsx": "Hero.tsx:9:7",
                    "css": {"file": "Hero.module.css", "line": 16, "column": 1},
                },
                {
                    "selector": "#external-title",
                    "tag": "h3",
                    "jsx": None,
                    "css": {"file": "theme.css", "line": 18, "column": 1},
                },
                {
                    "selector": "#tailwind-button",
                    "tag": "button",
                    "jsx": "App.tsx:15:9",
                    "css": None,
                },
            ]
            notepad_sent: set[str] = set()
            elements: list[dict[str, Any]] = []
            for index, item in enumerate(targets):
                selector = item["selector"]
                rect = await probe.page.target_rect(selector)
                if not rect:
                    report["problems"].append(f"{selector}: not found in the page")
                    continue
                # The pane can move when the inspector opens, so re-read it.
                if probe.pane_hwnd:
                    page_map = probe.pane_mapping()
                    if not page_map:
                        report["problems"].append(f"{selector}: page mapping lost")
                        continue
                rect = await probe.page.target_rect(selector) or rect
                cx = rect["x"] + rect["w"] / 2
                cy = rect["y"] + rect["h"] / 2
                hover = await probe.hover(page_map, cx, cy)
                hover_state = await probe.page.state()
                shot_hover = safe_grab(win, app_hwnd, out_dir / f"{name}_hover_{index}.png")
                click = await probe.click(page_map, cx, cy)
                state = await probe.wait_selected(selector.lstrip("#"))
                selected = state.get("selected") or {}
                entry: dict[str, Any] = {
                    "selector": selector,
                    "hover": {**hover, "state": {
                        "hoverTag": (hover_state or {}).get("hoverTag"),
                        "hoverVisible": (hover_state or {}).get("hoverVisible"),
                    }},
                    "hover_screenshot": shot_hover,
                    "click": click,
                    "selected": selected,
                    "resolutions": state.get("resolutions"),
                    "screenshot": safe_grab(win, app_hwnd, out_dir / f"{name}_selected_{index}.png"),
                }
                if selected.get("id") != selector.lstrip("#"):
                    report["problems"].append(
                        f"{selector}: the physical click selected {selected.get('id')!r}"
                    )
                if (hover_state or {}).get("hoverTag") != item["tag"]:
                    report["problems"].append(
                        f"{selector}: the hover box did not track the element"
                    )
                entry["overlay"] = (await probe.page.state() or {}).get("selectedRect")

                # ---- Copy from the inspector, physical click ----
                copies: list[dict[str, Any]] = []
                jsx_text = await probe.shell_eval(
                    "(() => { const el = document.querySelector('[data-testid=\"source-location\"]');"
                    " return el ? el.textContent.trim() : null; })()"
                )
                entry["jsx_text"] = jsx_text
                if item["jsx"]:
                    expected = jsx_text
                    before = read_clipboard()
                    control = await probe.click_control(shell_map, "Copy source location")
                    copied = await poll(
                        lambda: probe._text_is("Copy source location", "Copied"),
                        deadline_s=4.0,
                        interval=0.25,
                    )
                    value = read_clipboard()
                    label_before_shot = await probe.control_text("Copy source location")
                    label_shot = await probe.shell_zoom(
                        control.get("rect"),
                        out_dir / f"{name}_copy_label_{index}_jsx.png",
                    )
                    label_shot["label_text"] = label_before_shot
                    record = {
                        "kind": "jsx",
                        "control": control,
                        "label_screenshot": label_shot,
                        "expected": expected,
                        "actual": value,
                        "label_copied": bool(copied),
                        "match": bool(expected) and value == expected,
                        "clipboard_before": before,
                    }
                    if not record["match"]:
                        report["problems"].append(
                            f"{selector}: JSX copy wrote {value!r}, expected {expected!r}"
                        )
                    await probe.restore_focus()
                    if expected and expected not in notepad_sent:
                        record["notepad"] = await probe.notepad_paste(expected, f"jsx_{index}")
                        notepad_sent.add(expected)
                        await probe.restore_focus()
                    copies.append(record)

                css = item["css"]
                if css:
                    # Pick the resolved row by its real file and line, then use
                    # the label the inspector actually rendered for it.
                    row = next(
                        (
                            r
                            for r in (state.get("resolutions") or [])
                            if str(r.get("resolvedFile") or "").endswith(css["file"])
                            and r.get("resolvedLine") == css["line"]
                        ),
                        None,
                    )
                    entry["css_row"] = row
                    label = (
                        f"Copy CSS source {row['selector']}"
                        if row
                        else f"Copy CSS source {css['file']}:{css['line']}"
                    )
                    got = await poll(
                        lambda: probe.control_rect(label), deadline_s=6.0, interval=0.3
                    )
                    if not got or not row:
                        report["problems"].append(
                            f"{selector}: no rendered row for {css['file']}:{css['line']}"
                        )
                    else:
                        expected = f"{row.get('resolvedFile')}:{row.get('resolvedLine')}:{row.get('resolvedColumn')}"
                        before = read_clipboard()
                        control = await probe.click_control(shell_map, label)
                        copied = await poll(
                            lambda: probe._text_is(label, "Copied"),
                            deadline_s=4.0,
                            interval=0.25,
                        )
                        value = read_clipboard()
                        label_before_shot = await probe.control_text(label)
                        label_shot = await probe.shell_zoom(
                            control.get("rect"),
                            out_dir / f"{name}_copy_label_{index}_css{len(copies)}.png",
                        )
                        label_shot["label_text"] = label_before_shot
                        record = {
                            "kind": "css",
                            "label": label,
                            "label_screenshot": label_shot,
                            "control": control,
                            "expected": expected,
                            "actual": value,
                            "label_copied": bool(copied),
                            "expected_suffix": (
                                f"{css['file']}:{css['line']}:{row.get('resolvedColumn')}"
                            ),
                            "match": value == expected,
                            "suffix_match": bool(value)
                            and str(value).endswith(
                                f"{css['file']}:{css['line']}:{row.get('resolvedColumn')}"
                            ),
                            "clipboard_before": before,
                        }
                        if not record["match"]:
                            report["problems"].append(
                                f"{selector}: CSS copy wrote {value!r}, expected {expected!r}"
                            )
                        await probe.restore_focus()
                        if expected not in notepad_sent:
                            record["notepad"] = await probe.notepad_paste(expected, f"css_{index}")
                            notepad_sent.add(expected)
                            await probe.restore_focus()
                        copies.append(record)
                entry["copies"] = copies
                entry["copy_feedback_screenshot"] = safe_grab(
                    win, app_hwnd, out_dir / f"{name}_copy_feedback_{index}.png"
                )
                elements.append(entry)
            report["elements"] = elements

            # ---- 3. repeated selection already covered above ----
            # ---- 4. responsive media rule at a real 390 x 844 viewport ----
            await main.evaluate(
                build_invoke_js(
                    "browser_visual_viewport", {"tabId": TAB_ID, "width": 390, "height": 844}
                )
            )
            await asyncio.sleep(1.5)
            await main.evaluate(build_invoke_js("browser_visual_refresh", {"tabId": TAB_ID}))
            await asyncio.sleep(1.0)
            probe.pane_hwnd = pick_pane_hwnd(win, app_hwnd)
            page_map = probe.pane_mapping()
            rect = await probe.page.target_rect("#external-title")
            media: dict[str, Any] = {"page_mapping": page_map.as_dict() if page_map else None}
            if rect and page_map:
                cx, cy = rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2
                await probe.hover(page_map, cx, cy)
                media["click"] = await probe.click(page_map, cx, cy)
                state = await probe.wait_selected("external-title", deadline_s=20.0)
                media["font_size"] = await probe.page.eval(
                    "const el = document.querySelector('#external-title');"
                    " return el ? getComputedStyle(el).fontSize : null;"
                )
                media["selection"] = (state.get("selected") or {}).get("id")
                media["media_rows"] = [
                    r
                    for r in (state.get("resolutions") or [])
                    if r.get("media")
                ]
                media["screenshot"] = safe_grab(win, app_hwnd, out_dir / f"{name}_media_390.png")
            report["media"] = media
            media_rows = media.get("media_rows") or []
            if not any(
                str(r.get("resolvedFile")).endswith("theme.css") and r.get("resolvedLine") == 28
                for r in media_rows
            ):
                report["problems"].append("the media rule did not resolve to theme.css:28")
            if media.get("font_size") != "15px":
                report["problems"].append("the media rule did not apply at 390 x 844")
            await main.evaluate(build_invoke_js("browser_visual_viewport", {"tabId": TAB_ID}))
            await asyncio.sleep(1.0)

            # ---- 5. Refresh / Clear / Pause behave correctly ----
            probe.pane_hwnd = pick_pane_hwnd(win, app_hwnd)
            page_map = probe.pane_mapping()
            rect = await probe.page.target_rect("#hero-title")
            controls: dict[str, Any] = {}
            if rect and page_map:
                cx, cy = rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2
                await probe.hover(page_map, cx, cy)
                await probe.click(page_map, cx, cy)
                await asyncio.sleep(0.8)
                shell_map = probe.hwnd_mapping(probe.shell_hwnd) or shell_map
                # Open the verified authored row in the editor (physical click).
                open_label = "Open CSS source .responsive-title"
                open_row = await poll(
                    lambda: probe.control_rect(open_label), deadline_s=4.0, interval=0.3
                )
                if open_row:
                    controls["open_click"] = await probe.click_control(shell_map, open_label)
                    await asyncio.sleep(1.5)
                    editor = await probe.store()
                    path = str(editor.get("activeTabPath") or "").replace("\\", "/")
                    content = editor.get("activeContent") or ""
                    lines = content.split("\n") if content else []
                    controls["open"] = {
                        "active_tab": path,
                        "line_text": lines[17].strip() if len(lines) > 17 else None,
                        "graph_ok": path.endswith("fixtures/source_mapping/src/theme.css")
                        and len(lines) > 17
                        and lines[17].strip().startswith(".responsive-title"),
                    }
                    if not controls["open"]["graph_ok"]:
                        report["problems"].append(
                            "Open did not show theme.css line 18 in the editor"
                        )
                    # Back to the browser view for the remaining checks.
                    await main.evaluate(
                        """
                        (() => {
                          const btn = document.querySelector('button[aria-label="Browser Preview"][data-rail-item="true"]');
                          if (btn) btn.click();
                          return true;
                        })()
                        """
                    )
                    await asyncio.sleep(1.4)
                    probe.pane_hwnd = await poll(
                        lambda: asyncio.sleep(0, pick_pane_hwnd(win, app_hwnd)),
                        deadline_s=10.0,
                        interval=0.5,
                    )
                    for _ in range(3):
                        page_map = probe.pane_mapping()
                        again = await probe.page.target_rect("#hero-title")
                        if not page_map or not again:
                            await asyncio.sleep(0.6)
                            continue
                        ax = again["x"] + again["w"] / 2
                        ay = again["y"] + again["h"] / 2
                        await probe.hover(page_map, ax, ay)
                        controls["reselect_after_open"] = await probe.click(page_map, ax, ay)
                        after = await probe.wait_selected("hero-title")
                        if (after.get("selected") or {}).get("id") == "hero-title":
                            break
                        await asyncio.sleep(0.6)
                controls["after_open_selected"] = (
                    (await probe.store()).get("selected") or {}
                ).get("id")

                controls["refresh"] = await probe.click_control(shell_map, "Refresh inspector")
                await asyncio.sleep(1.2)
                controls["after_refresh"] = (await probe.store()).get("selected")
                controls["clear"] = await probe.click_control(shell_map, "Clear selection")
                await asyncio.sleep(0.8)
                controls["after_clear"] = (await probe.store()).get("selected")
                page_after_clear = await probe.page.state()
                controls["overlay_after_clear"] = {
                    "selectedVisible": (page_after_clear or {}).get("selectedVisible"),
                    "selectedTag": (page_after_clear or {}).get("selectedTag"),
                }
                if not controls["after_refresh"]:
                    report["problems"].append("Refresh lost the selection")
                if controls["after_clear"]:
                    report["problems"].append("Clear did not clear the selection")

                # Pause hands the tab to the user; the same control resumes it.
                pause_label = "Toggle agent browser control"
                paused_before = (await probe.store()).get("browserPaused")
                controls["pause"] = await probe.click_control(shell_map, pause_label)
                await asyncio.sleep(1.0)
                paused_after = (await probe.store()).get("browserPaused")
                controls["paused"] = {"before": paused_before, "after": paused_after}
                if paused_after == paused_before:
                    report["problems"].append("Pause did not change the paused state")
                shell_map = probe.hwnd_mapping(probe.shell_hwnd) or shell_map
                controls["resume"] = await probe.click_control(shell_map, pause_label)
                await asyncio.sleep(1.0)
                controls["paused_after_resume"] = (await probe.store()).get("browserPaused")
                if controls["paused_after_resume"] != paused_before:
                    report["problems"].append("Resume did not restore the paused state")

                # Selecting mode off, then the page must handle a real click.
                toggled_off = await probe.click_control(
                    shell_map, "Toggle Visual Design Mode"
                )
                await asyncio.sleep(1.0)
                controls["toggle_off"] = toggled_off
                controls["visual_mode_after_off"] = (await probe.store()).get("visualMode")
                probe.pane_hwnd = pick_pane_hwnd(win, app_hwnd)
                page_map = probe.pane_mapping()
                button_rect = await probe.page.target_rect("#tailwind-button")
                if page_map and button_rect:
                    bx = button_rect["x"] + button_rect["w"] / 2
                    by = button_rect["y"] + button_rect["h"] / 2
                    before_counter = await probe.page.eval(
                        "const el = document.querySelector('#counter');"
                        " return el ? el.textContent.trim() : null;"
                    )
                    controls["normal_click"] = await probe.click(page_map, bx, by)
                    await asyncio.sleep(0.6)
                    after_counter = await probe.page.eval(
                        "const el = document.querySelector('#counter');"
                        " return el ? el.textContent.trim() : null;"
                    )
                    controls["counter"] = {"before": before_counter, "after": after_counter}
                    if before_counter == after_counter:
                        report["problems"].append(
                            "the page did not handle a click after selection mode was off"
                        )
                    # Repeated selection: turn the mode on and select again.
                    await probe.click_control(shell_map, "Toggle Visual Design Mode")
                    await asyncio.sleep(1.0)
                    page_map = probe.pane_mapping() or page_map
                    second = await probe.page.target_rect("#hero-badge")
                    if page_map and second:
                        sx = second["x"] + second["w"] / 2
                        sy = second["y"] + second["h"] / 2
                        await probe.hover(page_map, sx, sy)
                        controls["reselect_click"] = await probe.click(page_map, sx, sy)
                        await asyncio.sleep(0.9)
                        controls["reselected_id"] = (
                            (await probe.store()).get("selected") or {}
                        ).get("id")
                        if controls["reselected_id"] != "hero-badge":
                            report["problems"].append("repeated selection did not update the inspector")
            # Leave the app as found: selecting off and no inspector selection.
            if (await probe.store()).get("visualMode"):
                shell_map = probe.hwnd_mapping(probe.shell_hwnd) or shell_map
                await probe.click_control(shell_map, "Toggle Visual Design Mode")
                await asyncio.sleep(0.8)
            report["controls"] = controls
            report["final_state"] = {
                "visualMode": (await probe.store()).get("visualMode"),
                "selected": ((await probe.store()).get("selected") or {}).get("id"),
            }
            report["final_screenshot"] = safe_grab(
                win, app_hwnd, out_dir / f"{name}_final.png"
            )
    finally:
        win.user32.SetCursorPos(saved_cursor[0], saved_cursor[1])
        try:
            set_topmost(win, app_hwnd, False)
        except Exception:  # noqa: BLE001 - cleanup only
            pass
    report["problems"] = list(dict.fromkeys(report["problems"]))
    (out_dir / f"{name}_physical_acceptance.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return report


BUILD_URL_JS = """
(() => {
  const input = document.querySelector('input[placeholder="Search or enter URL"]');
  if (!input) return false;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(input, %s);
  input.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
})()
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:5199/")
    parser.add_argument("--name", default="physical")
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--out-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args()
    report = asyncio.run(run(args.url, args.name, args.debug_port, args.out_dir))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / f"{args.name}_physical_acceptance.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    summary = {
        "calibration": report.get("calibration_log"),
        "page_ready": report.get("page_ready"),
        "foreground_is_app": report.get("foreground_is_app"),
        "select_mode": report.get("select_mode"),
        "elements": [
            {
                "selector": e.get("selector"),
                "selected": (e.get("selected") or {}).get("id"),
                "copies": [
                    {
                        "kind": c.get("kind"),
                        "expected": c.get("expected"),
                        "actual": c.get("actual"),
                        "match": c.get("match"),
                        "notepad_ok": (c.get("notepad") or {}).get("ok"),
                    }
                    for c in e.get("copies") or []
                ],
            }
            for e in report.get("elements") or []
        ],
        "media": {
            "font_size": (report.get("media") or {}).get("font_size"),
            "media_rows": (report.get("media") or {}).get("media_rows"),
        },
        "controls": report.get("controls"),
        "problems": report.get("problems"),
    }
    print(json.dumps(summary, indent=2))
    return 1 if report.get("problems") else 0


if __name__ == "__main__":
    raise SystemExit(main())
