"""Phase 4.0.1 — real Visual Design Mode element-selection probe.

Drives the running KRYTH desktop app (child WebView2) with real Win32 mouse
input, reads page state through the app's own `browser_action` command (the
child WebView2 is not a separate CDP target), and writes screenshots from the
real page.

Run the app first with:

    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
        apps/desktop/src-tauri/target/debug/kryth-desktop.exe

Then:

    rtk python benchmarks/ui_quality/visual_select_probe.py
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
from ctypes import wintypes
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.keyboard_probe import (  # noqa: E402
    INPUT_MOUSE,
    MOUSEEVENTF_ABSOLUTE,
    MOUSEEVENTF_MOVE,
    WinInput,
    _INPUT,
    _INPUTUNION,
    _MOUSEINPUT,
)
from benchmarks.ui_quality.live_desktop_capture import (  # noqa: E402
    Cdp,
    build_invoke_js,
    serve,
    wait_for_target,
)

FIXTURE_DIR = ROOT / "benchmarks" / "ui_quality" / "fixtures" / "visual_selection"
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase40" / "visual_selection"
TAB_ID = "tab-1"


def move_to(win: WinInput, screen_x: int, screen_y: int) -> int:
    metrics_x = win.user32.GetSystemMetrics(0)
    metrics_y = win.user32.GetSystemMetrics(1)
    abs_x = int(screen_x * 65535 / max(1, metrics_x - 1))
    abs_y = int(screen_y * 65535 / max(1, metrics_y - 1))
    event = _INPUT(
        INPUT_MOUSE,
        _INPUTUNION(
            mi=_MOUSEINPUT(abs_x, abs_y, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
        ),
    )
    return int(win._send([event]))


def window_rect(win: WinInput, hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    win.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def pick_pane_hwnd(win: WinInput, app_hwnd: int) -> int | None:
    """Largest visible render HWND smaller than the whole app window."""
    app = window_rect(win, app_hwnd)
    app_area = max(0, app[2] - app[0]) * max(0, app[3] - app[1])
    best: int | None = None
    best_area = 0
    for hwnd in win.render_hwnds(app_hwnd):
        if not win.user32.IsWindowVisible(hwnd):
            continue
        rect = window_rect(win, hwnd)
        area = max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])
        if area <= 0 or area >= app_area * 0.95:
            continue
        if area > best_area:
            best = hwnd
            best_area = area
    return best


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def grab_app(win: WinInput, app_hwnd: int, out_path: Path) -> dict[str, Any]:
    try:
        from PIL import ImageGrab
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Pillow unavailable: {exc}"}
    left, top, right, bottom = window_rect(win, app_hwnd)
    image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    image.save(out_path)
    return {
        "ok": True,
        "path": out_path.name,
        "width": image.width,
        "height": image.height,
        "sha256": sha256_file(out_path),
    }


class Page:
    """Child-page access through the app's existing browser_action command."""

    def __init__(self, main: Cdp, out_dir: Path) -> None:
        self.main = main
        self.out_dir = out_dir

    async def eval(self, body: str) -> Any:
        result = await self.main.evaluate(
            build_invoke_js(
                "browser_action",
                {
                    "action": "evaluate",
                    "params": {"script": body, "tab_id": TAB_ID},
                },
            )
        )
        if not isinstance(result, dict):
            return None
        text = result.get("text")
        if text is None:
            return None
        try:
            return json.loads(text)
        except (TypeError, json.JSONDecodeError):
            return text

    async def state(self) -> Any:
        return await self.eval("return window.__krythVisual.getState();")

    async def viewport(self) -> dict[str, Any]:
        return await self.eval(
            "return { w: window.innerWidth, h: window.innerHeight,"
            " dpr: window.devicePixelRatio || 1, url: location.href };"
        ) or {}

    async def ready(self) -> bool:
        return bool(await self.eval("return document.readyState === 'complete';"))

    async def shot(self, name: str) -> dict[str, Any]:
        vp = await self.viewport()
        width = int(vp.get("w") or 0)
        height = int(vp.get("h") or 0)
        if not width or not height:
            return {"ok": False, "error": "live viewport unavailable"}
        capture = await self.main.evaluate(
            build_invoke_js(
                "browser_action",
                {
                    "action": "capture_screenshot",
                    "params": {
                        "expected_width": width,
                        "expected_height": height,
                        "tab_id": TAB_ID,
                    },
                },
            )
        )
        if not isinstance(capture, dict) or not capture.get("screenshot_path"):
            return {"ok": False, "error": f"no screenshot_path: {capture}"}
        target = self.out_dir / f"{name}.png"
        shutil.copyfile(capture["screenshot_path"], target)
        return {
            "ok": True,
            "path": target.name,
            "width": capture.get("screenshot_width"),
            "height": capture.get("screenshot_height"),
            "bytes": capture.get("screenshot_bytes"),
            "sha256": sha256_file(target),
        }

    async def target_rect(self, selector: str, *, scroll: bool = True) -> dict[str, Any] | None:
        body = (
            "const el = document.querySelector(%s);\n"
            "if (!el) return null;\n"
            "%s"
            "const r = el.getBoundingClientRect();\n"
            "return { x: r.x, y: r.y, w: r.width, h: r.height,\n"
            "  iw: window.innerWidth, ih: window.innerHeight,\n"
            "  dpr: window.devicePixelRatio || 1, scrollY: window.scrollY };\n"
        ) % (
            json.dumps(selector),
            "el.scrollIntoView({ block: 'center', inline: 'center' });\n" if scroll else "",
        )
        return await self.eval(body)


async def click_mode_button(main: Cdp, desired: bool) -> dict[str, Any]:
    """Click the toolbar toggle until its aria-pressed matches `desired`."""
    info: dict[str, Any] = {}
    find = """
        (() => {
          const btn = [...document.querySelectorAll('button')].find((b) =>
            b.getAttribute('aria-label') === 'Toggle Visual Design Mode');
          if (!btn) return { found: false };
          return { found: true, pressed: btn.getAttribute('aria-pressed'),
                   text: (btn.textContent || '').trim() };
        })()
    """
    click = """
        (() => {
          const btn = [...document.querySelectorAll('button')].find((b) =>
            b.getAttribute('aria-label') === 'Toggle Visual Design Mode');
          if (!btn) return false;
          btn.click();
          return true;
        })()
    """
    for _ in range(4):
        info = await main.evaluate(find)
        if not info or not info.get("found"):
            return info or {"found": False}
        want = "true" if desired else "false"
        if str(info.get("pressed")) == want:
            return info
        await main.evaluate(click)
        await asyncio.sleep(0.55)
    return info


async def poll(fn, deadline_s: float = 5.0, interval: float = 0.15):
    deadline = time.monotonic() + deadline_s
    last = None
    while time.monotonic() < deadline:
        try:
            last = await fn()
        except Exception:  # noqa: BLE001
            last = None
        if last:
            return last
        await asyncio.sleep(interval)
    return last


async def select_with_real_mouse(
    win: WinInput,
    page: Page,
    pane_hwnd: int,
    selector: str,
    *,
    hover_shot: str | None = None,
    click: bool = True,
) -> dict[str, Any]:
    rect = await page.target_rect(selector)
    if not rect:
        return {"selector": selector, "found": False}
    await asyncio.sleep(0.25)
    rect = await page.target_rect(selector)
    # The pane moves when the React selection panel appears above the viewport,
    # so read its rect now instead of trusting the value captured earlier.
    pane = window_rect(win, pane_hwnd)
    left, top, right, bottom = pane
    # Tauri sizes the native child in logical pixels, while the page reports
    # devicePixelRatio for the display scale. Use the measured pane/viewport
    # ratio, not devicePixelRatio, to convert CSS points to screen pixels.
    pane_w = max(1, right - left)
    pane_h = max(1, bottom - top)
    vw = float(rect.get("iw") or pane_w)
    vh = float(rect.get("ih") or pane_h)
    scale_x = pane_w / vw if vw else 1.0
    scale_y = pane_h / vh if vh else 1.0
    sx = int(left + (rect["x"] + rect["w"] / 2) * scale_x)
    sy = int(top + (rect["y"] + rect["h"] / 2) * scale_y)
    move_to(win, sx, sy)
    await asyncio.sleep(0.35)
    record: dict[str, Any] = {
        "selector": selector,
        "found": True,
        "rect": rect,
        "screen_point": {"x": sx, "y": sy},
        "scale": {"x": round(scale_x, 4), "y": round(scale_y, 4)},
        "hover_state": await page.state(),
    }
    if hover_shot is not None:
        record["hover_screenshot"] = await page.shot(hover_shot)
    if click:
        win.click_at(sx, sy)
        await asyncio.sleep(0.45)
        record["after_click_state"] = await page.state()
    return record


async def run(debug_port: int, fixture_dir: Path, out_dir: Path) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    out_dir.mkdir(parents=True, exist_ok=True)
    win = WinInput()
    app_hwnd = win.find_app_window()
    httpd, base_url = serve(fixture_dir)
    page_url = f"{base_url}/select.html"

    report: dict[str, Any] = {
        "phase": "4.0.1",
        "fixture": str(fixture_dir),
        "page_url": page_url,
        "debug_port": debug_port,
        "input_method": "Win32 SendInput real mouse to the child WebView2",
        "app_hwnd": int(app_hwnd),
        "problems": [],
    }

    try:
        main_target = wait_for_target(debug_port)
        async with connect(main_target["webSocketDebuggerUrl"], max_size=None, open_timeout=20) as ws:
            main = Cdp(ws, main_target["id"])
            await main.send("Runtime.enable")
            page = Page(main, out_dir)

            bridge = await poll(
                lambda: main.evaluate("typeof window.__TAURI_INTERNALS__ === 'object'"),
                deadline_s=120,
                interval=1.0,
            )
            report["tauri_bridge_ready"] = bool(bridge)
            if not bridge:
                report["problems"].append("the main app never exposed __TAURI_INTERNALS__")
                return report

            ui_ready = await poll(
                lambda: main.evaluate(
                    "[...document.querySelectorAll('[role=\"tab\"]')]"
                    ".some((t) => (t.textContent || '').trim() === 'Browser Preview')"
                ),
                deadline_s=45,
                interval=0.5,
            )
            report["ui_ready"] = bool(ui_ready)

            mounted = await main.evaluate(
                """
                (() => {
                  const tabs = [...document.querySelectorAll('[role="tab"]')];
                  const tab = tabs.find((t) => (t.textContent || '').trim() === 'Browser Preview');
                  if (tab) { tab.click(); return { found: true }; }
                  return { found: false, body: (document.body.innerText || '').slice(0, 240) };
                })()
                """
            )
            report["browser_panel_mount"] = mounted
            if not mounted or not mounted.get("found"):
                report["problems"].append("BrowserPanel could not be mounted")
                return report
            await asyncio.sleep(0.5)

            # Close any stale browser tab so the next navigation creates a fresh
            # child WebView2 and the render HWND lookup is unambiguous.
            try:
                await main.evaluate(build_invoke_js("browser_close_tab", {"tabId": TAB_ID}))
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.3)

            typed = await main.evaluate(
                """
                (() => {
                  const input = document.querySelector('input[placeholder="Search or enter URL"]');
                  if (!input) return { found: false };
                  const setter = Object.getOwnPropertyDescriptor(
                    window.HTMLInputElement.prototype, 'value').set;
                  setter.call(input, %s);
                  input.dispatchEvent(new Event('input', { bubbles: true }));
                  return { found: true };
                })()
                """
                % json.dumps(page_url)
            )
            report["url_input"] = typed
            if not typed or not typed.get("found"):
                report["problems"].append("the browser URL input was not found")
                return report
            await asyncio.sleep(0.2)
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

            ready = await poll(page.ready, deadline_s=25, interval=0.4)
            report["page_ready"] = bool(ready)
            if not ready:
                report["problems"].append("the fixture page never reached readyState complete")
            await asyncio.sleep(0.5)

            viewport = await page.viewport()
            report["viewport"] = viewport
            pane_hwnd = pick_pane_hwnd(win, app_hwnd)
            if pane_hwnd is None:
                report["problems"].append("the child WebView2 render HWND was not found")
                return report
            pane = window_rect(win, pane_hwnd)
            point = wintypes.POINT((pane[0] + pane[2]) // 2, (pane[1] + pane[3]) // 2)
            under = int(win.user32.WindowFromPoint(point) or 0)
            report["pane"] = {
                "hwnd": int(pane_hwnd),
                "rect": pane,
                "window_from_point": under,
                "window_from_point_matches": under == int(pane_hwnd),
            }
            win.focus(app_hwnd, pane_hwnd)
            await asyncio.sleep(0.3)

            # A real click inside the pane is what gives Chromium's child
            # WebView2 real input focus (Phase 3.2 measured this: SetFocus
            # alone does not). Click padding, not a control, before enabling
            # the mode so the click lands on the page and not on an element
            # the selection script would intercept.
            focus_click = win.click_at(pane[0] + 8, pane[1] + 8)
            await asyncio.sleep(0.4)
            report["pane_focus_click"] = focus_click

            toggle = await click_mode_button(main, True)
            report["mode_toggle"] = toggle
            if not toggle or not toggle.get("found"):
                report["problems"].append("the Select toolbar button was not found")
                return report

            installed = await poll(
                lambda: page.eval(
                    "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                ),
                deadline_s=5,
            )
            report["mode_enabled"] = {
                "installed": bool(installed),
                "page_state": await page.state(),
                "app_screenshot": grab_app(win, app_hwnd, out_dir / "01_mode_enabled_app.png"),
            }
            if not installed:
                report["problems"].append("the page never installed Visual Design Mode")

            hover = await select_with_real_mouse(
                win,
                page,
                pane_hwnd,
                "#primary",
                hover_shot="02_hover_page",
                click=False,
            )
            report["hover"] = hover
            report["hover_app_screenshot"] = grab_app(
                win, app_hwnd, out_dir / "02_hover_app.png"
            )

            primary = await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            report["primary"] = primary
            # Move the real cursor to empty space so the persistent selected
            # ring is not confused with the hover box.
            pane_now = window_rect(win, pane_hwnd)
            move_to(win, pane_now[2] - 24, pane_now[3] - 24)
            await asyncio.sleep(0.4)
            report["selected_app_screenshot"] = grab_app(
                win, app_hwnd, out_dir / "03_selected_app.png"
            )
            report["selected_page_screenshot"] = await page.shot("03_selected_page")
            if not (primary.get("after_click_state") or {}).get("selectedTag"):
                report["problems"].append("a real click did not select the primary button")

            panel = await poll(
                lambda: main.evaluate(
                    "(() => { const p = document.querySelector('[data-testid=\"visual-selection-panel\"]');"
                    " return p ? p.innerText : null; })()"
                ),
                deadline_s=5,
            )
            report["react_panel"] = panel
            if not panel:
                report["problems"].append("the React selection panel never appeared")

            scroll_before = await page.state()
            scroll_y_before = await page.eval("return window.scrollY;")
            await page.eval("window.scrollBy(0, 100); return true;")
            await asyncio.sleep(0.45)
            scroll_after = await page.state()
            report["scroll"] = {
                "before": {
                    "selectedRect": (scroll_before or {}).get("selectedRect"),
                    "scrollY": scroll_y_before,
                },
                "after": {
                    "selectedRect": (scroll_after or {}).get("selectedRect"),
                    "scrollY": await page.eval("return window.scrollY;"),
                },
                "screenshot": await page.shot("04_after_scroll"),
            }
            report["scroll"]["moved"] = (
                (scroll_before or {}).get("selectedRect")
                != (scroll_after or {}).get("selectedRect")
            ) and bool((scroll_after or {}).get("selectedVisible"))

            cases = [
                ("nested_text", ".text strong"),
                ("svg", "#icon"),
                ("image", "#pic"),
                ("scrollable_child", "#deep"),
                ("viewport_edge", "#edge"),
            ]
            edge_records: list[dict[str, Any]] = []
            for name, selector in cases:
                record = await select_with_real_mouse(win, page, pane_hwnd, selector)
                record["name"] = name
                state = record.get("after_click_state") or {}
                record["selected_tag"] = state.get("selectedTag")
                record["identity"] = (state.get("lastSelection") or {}).get("identity")
                edge_records.append(record)
                if not state.get("selectedTag"):
                    report["problems"].append(f"{name}: real click did not select")
            report["edge_cases"] = edge_records

            # Clear through the React panel's own button, which clears both the
            # page overlay and the panel state in the store.
            clear_clicked = await main.evaluate(
                """
                (() => {
                  const panel = document.querySelector('[data-testid="visual-selection-panel"]');
                  if (!panel) return false;
                  const btn = [...panel.querySelectorAll('button')]
                    .find((b) => (b.textContent || '').trim() === 'Clear');
                  if (!btn) return false;
                  btn.click();
                  return true;
                })()
                """
            )
            report["clear_clicked"] = bool(clear_clicked)
            cleared = await poll(
                lambda: page.eval(
                    "const s = window.__krythVisual.getState();"
                    " return s.selectedTag === null && !s.selectedVisible;"
                ),
                deadline_s=5,
            )
            panel_gone = await poll(
                lambda: main.evaluate(
                    "!document.querySelector('[data-testid=\"visual-selection-panel\"]')"
                ),
                deadline_s=5,
            )
            report["clear"] = {
                "page_cleared": bool(cleared),
                "panel_gone": bool(panel_gone),
                "state": await page.state(),
            }
            if not cleared or not panel_gone:
                report["problems"].append("clearing did not fully clear the page and panel")

            await click_mode_button(main, False)
            uninstalled = await poll(
                lambda: page.eval(
                    "const s = window.__krythVisual.getState();"
                    " return !s.installed && !s.hasOverlay;"
                ),
                deadline_s=5,
            )
            report["disabled"] = {
                "uninstalled": bool(uninstalled),
                "state": await page.state(),
                "host_removed": await page.eval(
                    "return !document.getElementById('__kryth_vdm_host');"
                ),
            }
            if not uninstalled:
                report["problems"].append("disabling the mode left the overlay installed")

            await select_with_real_mouse(win, page, pane_hwnd, "#next")
            await asyncio.sleep(1.5)
            final_state = await main.evaluate(
                build_invoke_js(
                    "browser_action", {"action": "read_state", "params": {"tab_id": TAB_ID}}
                )
            )
            final_url = (final_state or {}).get("url") if isinstance(final_state, dict) else None
            report["normal_browsing"] = {
                "url": final_url,
                "navigated": bool(final_url and "after.html" in final_url),
            }
            if not report["normal_browsing"]["navigated"]:
                report["problems"].append(
                    "a real click with the mode disabled did not navigate the page"
                )

            report["selection_json"] = (
                (primary.get("after_click_state") or {}).get("lastSelection")
            )
    finally:
        httpd.shutdown()
        httpd.server_close()
        report["complete"] = not report["problems"]
        (out_dir / "visual_selection_report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--fixture-dir", type=Path, default=FIXTURE_DIR)
    parser.add_argument("--out-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args()

    if sys.platform != "win32":
        print("This probe needs Windows (Win32 SendInput).", file=sys.stderr)
        return 2

    report = asyncio.run(
        run(args.debug_port, args.fixture_dir.resolve(), args.out_dir.resolve())
    )
    summary = {
        "complete": report.get("complete"),
        "problems": report.get("problems"),
        "viewport": report.get("viewport"),
        "mode_enabled": (report.get("mode_enabled") or {}).get("page_state"),
        "hover": (report.get("hover") or {}).get("hover_state"),
        "selected": (report.get("primary") or {}).get("after_click_state"),
        "react_panel": report.get("react_panel"),
        "scroll": report.get("scroll"),
        "clear": report.get("clear"),
        "disabled": report.get("disabled"),
        "normal_browsing": report.get("normal_browsing"),
        "edge_cases": [
            {
                "name": item.get("name"),
                "selected_tag": item.get("selected_tag"),
                "identity": item.get("identity"),
            }
            for item in (report.get("edge_cases") or [])
        ],
        "selection_json": report.get("selection_json"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\nevidence: {args.out_dir.resolve()}")
    return 0 if report.get("complete") else 1


if __name__ == "__main__":
    raise SystemExit(main())
