"""Phase 4.0.2 — real Element Inspector probe.

Drives the running KRYTH desktop app with real Win32 mouse input, selects
elements in the child WebView2, and compares the React inspector against the
page's own `getComputedStyle()` / `getBoundingClientRect()` values.

Run the app first with:

    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
        apps/desktop/src-tauri/target/debug/kryth-desktop.exe

Then:

    rtk python benchmarks/ui_quality/visual_inspector_probe.py
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
from ctypes import wintypes
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.visual_select_probe import (  # noqa: E402
    Page,
    click_mode_button,
    grab_app,
    pick_pane_hwnd,
    poll,
    select_with_real_mouse,
    window_rect,
)
from benchmarks.ui_quality.keyboard_probe import WinInput  # noqa: E402
from benchmarks.ui_quality.live_desktop_capture import (  # noqa: E402
    Cdp,
    build_invoke_js,
    serve,
    wait_for_target,
)

FIXTURE_DIR = ROOT / "benchmarks" / "ui_quality" / "fixtures" / "visual_selection"
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase402"
TAB_ID = "tab-1"
PANEL = '[data-testid="element-inspector"]'

SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SW_RESTORE = 9
SW_SHOWMAXIMIZED = 3

INSPECTOR_JS = """
(() => {
  const panel = document.querySelector('[data-testid="element-inspector"]');
  if (!panel) return { found: false };
  const rows = {};
  panel.querySelectorAll('div').forEach((row) => {
    const kids = row.children;
    if (kids.length !== 2) return;
    if (kids[0].tagName !== 'SPAN' || kids[1].tagName !== 'SPAN') return;
    const label = (kids[0].textContent || '').trim();
    const value = kids[1].querySelector('span.font-mono');
    if (label && value) rows[label] = (value.textContent || '').trim();
  });
  const box = panel.querySelector('[data-testid="box-model"]');
  const content = panel.querySelector('[data-testid="box-model-content"]');
  const text = panel.innerText || '';
  return {
    found: true,
    rows,
    boxModel: box ? (box.innerText || '').replace(/\\s+/g, ' ').trim() : null,
    contentText: content ? (content.textContent || '').trim() : null,
    emptyState: text.includes('Click an element in the page'),
    loading: text.includes('Refreshing computed styles'),
    text: text.slice(0, 2000),
  };
})()
"""

EXPECTED_JS = """
return (() => {
  const el = document.querySelector(%s);
  if (!el) return null;
  const cs = getComputedStyle(el);
  const r = el.getBoundingClientRect();
  const pr = el.parentElement ? el.parentElement.getBoundingClientRect() : null;
  const sides = [];
  if (pr) {
    if (r.left < pr.left - 0.5) sides.push('left');
    if (r.top < pr.top - 0.5) sides.push('top');
    if (r.right > pr.right + 0.5) sides.push('right');
    if (r.bottom > pr.bottom + 0.5) sides.push('bottom');
  }
  return {
    tag: el.tagName.toLowerCase(),
    id: el.id || null,
    classes: [...el.classList],
    rect: { x: r.x, y: r.y, width: r.width, height: r.height,
            top: r.top, right: r.right, bottom: r.bottom, left: r.left },
    display: cs.display,
    position: cs.position,
    box_sizing: cs.boxSizing,
    z_index: cs.zIndex,
    overflow_x: cs.overflowX,
    overflow_y: cs.overflowY,
    font_size: cs.fontSize,
    font_weight: cs.fontWeight,
    line_height: cs.lineHeight,
    letter_spacing: cs.letterSpacing,
    color: cs.color,
    background_color: cs.backgroundColor,
    border_radius: cs.borderRadius,
    opacity: cs.opacity,
    visibility: cs.visibility,
    cursor: cs.cursor,
    border: { top: cs.borderTopWidth, right: cs.borderRightWidth,
              bottom: cs.borderBottomWidth, left: cs.borderLeftWidth },
    padding: { top: cs.paddingTop, right: cs.paddingRight,
               bottom: cs.paddingBottom, left: cs.paddingLeft },
    margin: { top: cs.marginTop, right: cs.marginRight,
              bottom: cs.marginBottom, left: cs.marginLeft },
    viewport: { width: window.innerWidth, height: window.innerHeight },
    dpr: window.devicePixelRatio || 1,
    in_viewport: r.bottom > 0 && r.right > 0 && r.top < window.innerHeight && r.left < window.innerWidth,
    overflows_parent: sides.length > 0,
    overflow_sides: sides,
  };
})()
"""


def round2(value: float) -> float:
    return round(float(value) + 0.0, 2)


def parse_px(value: Any) -> float:
    try:
        return float(str(value).replace("px", "").strip())
    except ValueError:
        return 0.0


class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, label: str, actual: Any, expected: Any, ok: bool) -> None:
        self.items.append(
            {"label": label, "actual": actual, "expected": expected, "ok": bool(ok)}
        )

    def eq(self, label: str, actual: Any, expected: Any) -> None:
        self.add(label, actual, expected, actual == expected)

    def num(self, label: str, actual: Any, expected: Any, tol: float = 0.021) -> None:
        try:
            ok = abs(float(actual) - float(expected)) <= tol
        except (TypeError, ValueError):
            ok = False
        self.add(label, actual, expected, ok)

    def failures(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not item["ok"]]


async def read_inspector(main: Cdp) -> dict[str, Any]:
    result = await main.evaluate(INSPECTOR_JS)
    return result if isinstance(result, dict) else {"found": False}


async def click_inspector_button(main: Cdp, label: str) -> bool:
    body = """
    (() => {
      const panel = document.querySelector('%s');
      if (!panel) return false;
      const btn = panel.querySelector('button[aria-label=' + JSON.stringify(%s) + ']');
      if (!btn) return false;
      btn.click();
      return true;
    })()
    """ % (PANEL, json.dumps(label))
    return bool(await main.evaluate(body))


async def wait_inspector(main: Cdp, predicate, deadline_s: float = 6.0):
    last = None

    async def check():
        nonlocal last
        last = await read_inspector(main)
        return last if predicate(last) else None

    return await poll(check, deadline_s=deadline_s, interval=0.2) or last


async def navigate_with_url_bar(main: Cdp, url: str) -> dict[str, Any]:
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
        % json.dumps(url)
    )
    await asyncio.sleep(0.2)
    clicked = await main.evaluate(
        """
        (() => {
          const open = [...document.querySelectorAll('button')]
            .find((b) => (b.textContent || '').trim() === 'Open');
          if (open) { open.click(); return true; }
          return false;
        })()
        """
    )
    return {"typed": typed, "clicked": bool(clicked)}


def resize_app_window(win: WinInput, hwnd: int, delta_w: int, delta_h: int) -> dict[str, Any]:
    before = window_rect(win, hwnd)
    cur_w = max(1, before[2] - before[0])
    cur_h = max(1, before[3] - before[1])
    screen_w = int(win.user32.GetSystemMetrics(0))
    screen_h = int(win.user32.GetSystemMetrics(1))
    target_w = min(screen_w - 40, max(820, cur_w + delta_w))
    target_h = min(screen_h - 80, max(560, cur_h + delta_h))
    zoomed = bool(win.user32.IsZoomed(hwnd))
    if zoomed:
        win.user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.3)
        before = window_rect(win, hwnd)
    ok = bool(
        win.user32.SetWindowPos(
            hwnd,
            0,
            before[0],
            before[1],
            target_w,
            target_h,
            SWP_NOMOVE | SWP_NOZORDER,
        )
    )
    return {
        "ok": ok,
        "was_maximized": zoomed,
        "before_rect": before,
        "target": {"width": target_w, "height": target_h},
    }


async def select_and_compare(
    name: str,
    selector: str,
    *,
    win: WinInput,
    main: Cdp,
    page: Page,
    app_hwnd: int,
    pane_hwnd: int,
    out_dir: Path,
) -> dict[str, Any]:
    record = await select_with_real_mouse(win, page, pane_hwnd, selector)
    await asyncio.sleep(0.7)
    selection = (record.get("after_click_state") or {}).get("lastSelection")
    expected = await page.eval(EXPECTED_JS % json.dumps(selector))
    inspector = await read_inspector(main)
    rows = inspector.get("rows") or {}
    checks = Checks()

    if not record.get("found") or not selection or not expected or not inspector.get("found"):
        return {
            "name": name,
            "selector": selector,
            "found": bool(record.get("found")),
            "selected": bool(selection),
            "expected": bool(expected),
            "inspector_found": bool(inspector.get("found")),
            "checks": [],
            "failures": [{"label": "selection", "actual": "missing", "expected": "present"}],
            "screenshot": grab_app(win, app_hwnd, out_dir / f"{name}_app.png"),
        }

    ident = selection["identity"]
    layout = selection["layout"]
    rect = layout["rect"]
    typo = selection["typography"]
    appear = selection["appearance"]
    resp = selection["responsive"]
    er = expected["rect"]

    # Payload (page script) vs the page's own computed values.
    checks.eq("identity.tag", ident["tag"], expected["tag"])
    checks.eq("identity.id", ident["id"], expected["id"])
    checks.eq("identity.classes", ident["classes"], expected["classes"])
    for key in ("x", "y", "width", "height", "top", "right", "bottom", "left"):
        checks.num(f"payload.rect.{key}", rect[key], round2(er[key]))
    for key in (
        "display",
        "position",
        "box_sizing",
        "z_index",
        "overflow_x",
        "overflow_y",
    ):
        checks.eq(f"payload.layout.{key}", layout[key], expected[key])
    for key in (
        "font_size",
        "font_weight",
        "line_height",
        "letter_spacing",
        "color",
    ):
        checks.eq(f"payload.typography.{key}", typo[key], expected[key])
    for key in (
        "background_color",
        "border_radius",
        "opacity",
        "visibility",
        "cursor",
    ):
        checks.eq(f"payload.appearance.{key}", appear[key], expected[key])
    for side in ("top", "right", "bottom", "left"):
        checks.num(f"payload.border.{side}", parse_px(layout["border"][side]), parse_px(expected["border"][side]))
        checks.num(f"payload.padding.{side}", parse_px(layout["padding"][side]), parse_px(expected["padding"][side]))
        checks.num(f"payload.margin.{side}", parse_px(layout["margin"][side]), parse_px(expected["margin"][side]))
    checks.eq("payload.responsive.viewport", resp["viewport"], expected["viewport"])
    checks.num("payload.responsive.dpr", resp["device_pixel_ratio"], expected["dpr"])
    checks.eq("payload.responsive.in_viewport", resp["in_viewport"], expected["in_viewport"])
    checks.eq("payload.responsive.overflows_parent", resp["overflows_parent"], expected["overflows_parent"])
    checks.eq("payload.responsive.overflow_sides", resp["overflow_sides"], expected["overflow_sides"])

    # Inspector DOM vs the payload it renders.
    checks.eq("inspector.Tag", rows.get("Tag"), ident["tag"])
    checks.eq("inspector.ID", rows.get("ID"), ident["id"] or "—")
    checks.eq("inspector.Classes", rows.get("Classes"), " ".join(ident["classes"]) or "—")
    checks.eq("inspector.Selector", rows.get("Selector"), ident["selector"])
    checks.eq("inspector.Page URL", rows.get("Page URL"), selection["metadata"]["url"])
    for key, label in (("x", "X"), ("y", "Y"), ("width", "Width"), ("height", "Height")):
        checks.num(f"inspector.{label}", rows.get(label), rect[key])
    checks.eq("inspector.Display", rows.get("Display"), layout["display"])
    checks.eq("inspector.Position", rows.get("Position"), layout["position"])
    checks.eq("inspector.Box sizing", rows.get("Box sizing"), layout["box_sizing"])
    checks.eq("inspector.Z-index", rows.get("Z-index"), layout["z_index"])
    checks.eq("inspector.Overflow X", rows.get("Overflow X"), layout["overflow_x"])
    checks.eq("inspector.Overflow Y", rows.get("Overflow Y"), layout["overflow_y"])
    checks.eq("inspector.Font size", rows.get("Font size"), typo["font_size"])
    checks.eq("inspector.Font weight", rows.get("Font weight"), typo["font_weight"])
    checks.eq("inspector.Line height", rows.get("Line height"), typo["line_height"])
    checks.eq("inspector.Letter spacing", rows.get("Letter spacing"), typo["letter_spacing"])
    checks.eq("inspector.Text color", rows.get("Text color"), typo["color"])
    checks.eq("inspector.Background", rows.get("Background"), appear["background_color"])
    checks.eq("inspector.Border radius", rows.get("Border radius"), appear["border_radius"])
    checks.eq("inspector.Opacity", rows.get("Opacity"), appear["opacity"])
    checks.eq("inspector.Visibility", rows.get("Visibility"), appear["visibility"])
    checks.eq("inspector.Cursor", rows.get("Cursor"), appear["cursor"])

    vp = resp["viewport"]
    checks.eq("inspector.Viewport", rows.get("Viewport"), f'{vp["width"]} × {vp["height"]}')
    checks.num("inspector.DPR", rows.get("Device pixel ratio"), resp["device_pixel_ratio"])
    checks.eq(
        "inspector.Element",
        rows.get("Element"),
        f'{rect["width"]} × {rect["height"]}',
    )
    checks.eq(
        "inspector.Inside viewport",
        rows.get("Inside viewport"),
        "Yes" if resp["in_viewport"] else "No",
    )
    if resp["overflows_parent"]:
        checks.eq(
            "inspector.Overflows parent",
            rows.get("Overflows parent"),
            f'Yes ({", ".join(resp["overflow_sides"])})',
        )
    else:
        checks.eq("inspector.Overflows parent", rows.get("Overflows parent"), "No")

    # Box model computed from the exact payload measurements.
    content_w = round2(
        max(
            0.0,
            rect["width"]
            - parse_px(layout["border"]["left"])
            - parse_px(layout["border"]["right"])
            - parse_px(layout["padding"]["left"])
            - parse_px(layout["padding"]["right"]),
        )
    )
    content_h = round2(
        max(
            0.0,
            rect["height"]
            - parse_px(layout["border"]["top"])
            - parse_px(layout["border"]["bottom"])
            - parse_px(layout["padding"]["top"])
            - parse_px(layout["padding"]["bottom"]),
        )
    )
    content_text = inspector.get("contentText") or ""
    match = re.search(r"content\s+([\d.]+)×([\d.]+)", content_text)
    checks.eq(
        "inspector.border-widths",
        "\n".join(
            [
                rows.get("Border width", ""),
                rows.get("Margin", ""),
                rows.get("Padding", ""),
            ]
        ),
        "\n".join(
            [
                f'{layout["border"]["top"]} {layout["border"]["right"]} {layout["border"]["bottom"]} {layout["border"]["left"]}',
                f'{layout["margin"]["top"]} {layout["margin"]["right"]} {layout["margin"]["bottom"]} {layout["margin"]["left"]}',
                f'{layout["padding"]["top"]} {layout["padding"]["right"]} {layout["padding"]["bottom"]} {layout["padding"]["left"]}',
            ]
        ),
    )
    if match:
        checks.num("boxmodel.content.width", match.group(1), content_w)
        checks.num("boxmodel.content.height", match.group(2), content_h)
    else:
        checks.add("boxmodel.content", content_text, f"content {content_w}×{content_h}", False)
    checks.add(
        "boxmodel.diagram",
        bool(inspector.get("boxModel")),
        True,
        bool(inspector.get("boxModel")),
    )

    selection_path = out_dir / f"selection_{name}.json"
    selection_path.write_text(json.dumps(selection, indent=2), encoding="utf-8")

    record.update(
        {
            "name": name,
            "checks": checks.items,
            "failures": checks.failures(),
            "inspector_text": inspector.get("text"),
            "box_model": inspector.get("boxModel"),
            "app_screenshot": grab_app(win, app_hwnd, out_dir / f"{name}_app.png"),
            "page_screenshot": await page.shot(f"{name}_page"),
            "selection_path": selection_path.name,
        }
    )
    return record


async def run(debug_port: int, fixture_dir: Path, out_dir: Path) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    out_dir.mkdir(parents=True, exist_ok=True)
    win = WinInput()
    app_hwnd = win.find_app_window()
    httpd, base_url = serve(fixture_dir)
    page_url = f"{base_url}/select.html"

    report: dict[str, Any] = {
        "phase": "4.0.2",
        "fixture": str(fixture_dir),
        "page_url": page_url,
        "debug_port": debug_port,
        "input_method": "Win32 SendInput real mouse to the child WebView2",
        "app_hwnd": int(app_hwnd),
        "problems": [],
        "targets": [],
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

            # Start from a known-off mode: a previous run can leave the toggle
            # pressed, and the reopened tab then never gets the script.
            reset = await click_mode_button(main, False)
            report["mode_reset"] = reset
            await asyncio.sleep(0.5)

            try:
                await main.evaluate(build_invoke_js("browser_close_tab", {"tabId": TAB_ID}))
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.3)

            nav = await navigate_with_url_bar(main, page_url)
            report["open_fixture"] = nav
            ready = await poll(page.ready, deadline_s=25, interval=0.4)
            report["page_ready"] = bool(ready)
            if not ready:
                report["problems"].append("the fixture page never reached readyState complete")
            await asyncio.sleep(0.6)

            report["viewport"] = await page.viewport()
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
                "window_from_point_matches": under == int(pane_hwnd),
            }
            win.focus(app_hwnd, pane_hwnd)
            await asyncio.sleep(0.3)
            win.click_at(pane[0] + 8, pane[1] + 8)
            await asyncio.sleep(0.4)

            toggle = await click_mode_button(main, True)
            report["mode_toggle"] = toggle
            if not toggle or not toggle.get("found"):
                report["problems"].append("the Select toolbar button was not found")
                return report

            installed = await poll(
                lambda: page.eval(
                    "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                ),
                deadline_s=6,
            )
            report["mode_enabled"] = bool(installed)
            if not installed:
                report["problems"].append("the page never installed Visual Design Mode")
            empty = await wait_inspector(main, lambda i: i.get("emptyState"))
            report["initial_inspector"] = {
                "empty_state": bool((empty or {}).get("emptyState")),
                "text": (empty or {}).get("text"),
                "screenshot": grab_app(win, app_hwnd, out_dir / "00_inspector_empty_app.png"),
            }
            if not (empty or {}).get("emptyState"):
                report["problems"].append("the inspector did not show its empty state")
            await asyncio.sleep(0.4)

            targets = [
                ("heading", "#title"),
                ("button", "#primary"),
                ("image", "#pic"),
                ("nested", ".text strong"),
                ("scrollable_child", "#deep"),
            ]
            for name, selector in targets:
                record = await select_and_compare(
                    name,
                    selector,
                    win=win,
                    main=main,
                    page=page,
                    app_hwnd=app_hwnd,
                    pane_hwnd=pane_hwnd,
                    out_dir=out_dir,
                )
                report["targets"].append(record)
                if record.get("failures"):
                    report["problems"].append(
                        f"{name}: {len(record['failures'])} inspector checks failed"
                    )

            # --- scroll: the rect merge must move the live measurements. ---
            await select_with_real_mouse(win, page, pane_hwnd, "#title")
            await asyncio.sleep(0.6)
            before = await read_inspector(main)
            before_top = (before.get("rows") or {}).get("Top")
            before_state = await page.state()
            scroll_y = await page.eval("return window.scrollY;")
            await page.eval("window.scrollBy(0, 120); return true;")
            await asyncio.sleep(0.6)
            after = await read_inspector(main)
            after_top = (after.get("rows") or {}).get("Top")
            after_state = await page.state()
            expected_after = await page.eval(EXPECTED_JS % json.dumps("#title"))
            report["scroll"] = {
                "scrollY_before": scroll_y,
                "scrollY_after": await page.eval("return window.scrollY;"),
                "inspector_top_before": before_top,
                "inspector_top_after": after_top,
                "overlay_before": (before_state or {}).get("selectedRect"),
                "overlay_after": (after_state or {}).get("selectedRect"),
                "expected_top": round2(expected_after["rect"]["top"]),
                "screenshot": grab_app(win, app_hwnd, out_dir / "scroll_after_app.png"),
            }
            try:
                moved = abs(float(after_top) - float(before_top)) > 1
                matches = abs(float(after_top) - round2(expected_after["rect"]["top"])) <= 0.021
            except (TypeError, ValueError):
                moved = matches = False
            report["scroll"]["moved"] = moved
            report["scroll"]["matches_page"] = matches
            if not moved or not matches:
                report["problems"].append(
                    "scroll did not update the inspector measurements to the page rect"
                )

            # --- resize: the viewport row only updates through a rect merge. ---
            await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            await asyncio.sleep(0.6)
            before_resize = await read_inspector(main)
            vp_before = (before_resize.get("rows") or {}).get("Viewport")
            dims_before = await page.viewport()
            resize_info = resize_app_window(win, app_hwnd, 140, 90)
            await asyncio.sleep(1.4)
            pane_after = window_rect(win, pane_hwnd)
            after_resize = await read_inspector(main)
            dims_after = await page.viewport()
            expected_resized = await page.eval(EXPECTED_JS % json.dumps("#primary"))
            rows_after = after_resize.get("rows") or {}
            vp_after = rows_after.get("Viewport")
            report["resize"] = {
                "info": resize_info,
                "pane_before": pane,
                "pane_after": pane_after,
                "viewport_before": dims_before,
                "viewport_after": dims_after,
                "inspector_viewport_before": vp_before,
                "inspector_viewport_after": vp_after,
                "element_after": rows_after.get("Element"),
                "expected_element": f'{round2(expected_resized["rect"]["width"])} × {round2(expected_resized["rect"]["height"])}',
                "screenshot": grab_app(win, app_hwnd, out_dir / "resize_after_app.png"),
            }
            try:
                viewport_changed = (
                    dims_before.get("w") != dims_after.get("w")
                    or dims_before.get("h") != dims_after.get("h")
                )
                inspector_viewport_changed = vp_before != vp_after
                inspector_viewport_matches = vp_after == f'{dims_after.get("w")} × {dims_after.get("h")}'
                shown = str(rows_after.get("Element") or "").split("×")
                element_matches = (
                    len(shown) == 2
                    and abs(float(shown[0]) - expected_resized["rect"]["width"]) <= 0.021
                    and abs(float(shown[1]) - expected_resized["rect"]["height"]) <= 0.021
                )
            except Exception:  # noqa: BLE001
                viewport_changed = inspector_viewport_changed = inspector_viewport_matches = element_matches = False
            report["resize"].update(
                {
                    "viewport_changed": bool(viewport_changed),
                    "inspector_viewport_changed": bool(inspector_viewport_changed),
                    "inspector_viewport_matches": bool(inspector_viewport_matches),
                    "element_matches": bool(element_matches),
                }
            )
            # Restore the original window size so later screenshots are comparable.
            win.user32.SetWindowPos(
                app_hwnd,
                0,
                resize_info["before_rect"][0],
                resize_info["before_rect"][1],
                max(1, resize_info["before_rect"][2] - resize_info["before_rect"][0]),
                max(1, resize_info["before_rect"][3] - resize_info["before_rect"][1]),
                SWP_NOMOVE | SWP_NOZORDER,
            )
            if resize_info.get("was_maximized"):
                win.user32.ShowWindow(app_hwnd, SW_SHOWMAXIMIZED)
            await asyncio.sleep(1.2)
            if not (
                viewport_changed
                and inspector_viewport_changed
                and inspector_viewport_matches
                and element_matches
            ):
                report["problems"].append(
                    "resize did not update the inspector viewport/element measurements"
                )

            # --- refresh: a changed computed style must reach the inspector. ---
            await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            await asyncio.sleep(0.5)
            before_refresh = await read_inspector(main)
            old_bg = (before_refresh.get("rows") or {}).get("Background")
            await page.eval(
                "const el = document.querySelector('#primary');"
                " el.style.backgroundColor = 'rgb(220, 38, 38)'; return true;"
            )
            await asyncio.sleep(0.3)
            clicked_refresh = await click_inspector_button(main, "Refresh inspector")
            refreshed = await wait_inspector(
                main,
                lambda i: (i.get("rows") or {}).get("Background") == "rgb(220, 38, 38)",
                deadline_s=6,
            )
            new_bg = (refreshed.get("rows") or {}).get("Background")
            expected_bg = await page.eval(
                "return getComputedStyle(document.querySelector('#primary')).backgroundColor;"
            )
            report["refresh"] = {
                "clicked": clicked_refresh,
                "background_before": old_bg,
                "background_after": new_bg,
                "page_computed": expected_bg,
                "updated": new_bg == expected_bg and new_bg != old_bg,
                "screenshot": grab_app(win, app_hwnd, out_dir / "refresh_after_app.png"),
            }
            if not report["refresh"]["updated"]:
                report["problems"].append("refresh did not re-read the changed computed style")

            # --- full inspector screenshots: the property list scrolls. ---
            full_shots: list[dict[str, Any]] = []
            for label, top in (("top", 0), ("middle", 380), ("bottom", 99999)):
                scrolled = await main.evaluate(
                    """
                    (() => {
                      const panel = document.querySelector('%s');
                      if (!panel) return false;
                      const body = panel.querySelector('.overflow-y-auto');
                      if (!body) return false;
                      body.scrollTop = %d;
                      return { top: body.scrollTop, height: body.scrollHeight,
                               client: body.clientHeight };
                    })()
                    """
                    % (PANEL, top)
                )
                await asyncio.sleep(0.35)
                full_shots.append(
                    {
                        "position": label,
                        "scroll": scrolled,
                        "screenshot": grab_app(
                            win, app_hwnd, out_dir / f"inspector_{label}_app.png"
                        ),
                    }
                )
            report["inspector_screenshots"] = full_shots

            # --- clear: the inspector must return to the empty state. ---
            clicked_clear = await click_inspector_button(main, "Clear selection")
            cleared = await wait_inspector(main, lambda i: i.get("emptyState"))
            page_cleared = await poll(
                lambda: page.eval(
                    "const s = window.__krythVisual.getState();"
                    " return s.selectedTag === null && !s.selectedVisible;"
                ),
                deadline_s=5,
            )
            report["clear"] = {
                "clicked": clicked_clear,
                "inspector_empty": bool((cleared or {}).get("emptyState")),
                "page_cleared": bool(page_cleared),
                "screenshot": grab_app(win, app_hwnd, out_dir / "clear_app.png"),
            }
            if not report["clear"]["inspector_empty"] or not report["clear"]["page_cleared"]:
                report["problems"].append("clear did not empty both the inspector and the page")

            # --- navigation: stale data must not survive a new document. ---
            await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            await asyncio.sleep(0.5)
            selected_before_nav = await read_inspector(main)
            await navigate_with_url_bar(main, f"{base_url}/after.html")
            navigated = await poll(
                lambda: page.eval("return location.href.includes('after.html');"),
                deadline_s=20,
                interval=0.4,
            )
            after_nav = await wait_inspector(main, lambda i: i.get("emptyState"), deadline_s=8)
            report["navigation"] = {
                "navigated": bool(navigated),
                "had_selection_before": bool((selected_before_nav.get("rows") or {}).get("Selector")),
                "inspector_empty_after": bool((after_nav or {}).get("emptyState")),
                "url": await page.eval("return location.href;"),
                "page_state": await page.state(),
                "screenshot": grab_app(win, app_hwnd, out_dir / "navigation_app.png"),
            }
            if not navigated or not report["navigation"]["inspector_empty_after"]:
                report["problems"].append(
                    "navigation did not clear the inspector (or never navigated)"
                )

            # --- tab switch: selecting in the new page, then a new tab. ---
            install_after_nav = await poll(
                lambda: page.eval(
                    "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                ),
                deadline_s=6,
            )
            tab_switch: dict[str, Any] = {"installed_after_nav": bool(install_after_nav)}
            if install_after_nav:
                await select_with_real_mouse(win, page, pane_hwnd, "#after-title")
                await asyncio.sleep(0.6)
                inspector_before_tab = await read_inspector(main)
                tab_switch["selected_before"] = (
                    (inspector_before_tab.get("rows") or {}).get("Tag"),
                    (inspector_before_tab.get("rows") or {}).get("Selector"),
                )
                clicked_new_tab = await main.evaluate(
                    """
                    (() => {
                      const btn = document.querySelector('button[aria-label="New browser tab"]');
                      if (!btn) return false;
                      btn.click();
                      return true;
                    })()
                    """
                )
                await asyncio.sleep(0.9)
                after_tab = await wait_inspector(main, lambda i: i.get("emptyState"))
                tab_switch["new_tab_clicked"] = bool(clicked_new_tab)
                tab_switch["inspector_empty_after"] = bool((after_tab or {}).get("emptyState"))
                tab_switch["screenshot"] = grab_app(
                    win, app_hwnd, out_dir / "tab_switch_app.png"
                )
                if not tab_switch["inspector_empty_after"]:
                    report["problems"].append("switching tabs left stale inspector data")
            report["tab_switch"] = tab_switch

            report["inspector_checks"] = sum(
                len(item.get("checks") or []) for item in report["targets"]
            )
            report["inspector_check_failures"] = sum(
                len(item.get("failures") or []) for item in report["targets"]
            )
    finally:
        httpd.shutdown()
        httpd.server_close()
        report["complete"] = not report["problems"]
        (out_dir / "inspector_report.json").write_text(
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
        "initial_inspector": (report.get("initial_inspector") or {}).get("empty_state"),
        "targets": [
            {
                "name": item.get("name"),
                "selector": item.get("selector"),
                "checks": len(item.get("checks") or []),
                "failures": item.get("failures"),
                "element": (item.get("checks") and {
                    "element": next(
                        (c["actual"] for c in item["checks"] if c["label"] == "inspector.Element"),
                        None,
                    ),
                    "selector": next(
                        (c["actual"] for c in item["checks"] if c["label"] == "inspector.Selector"),
                        None,
                    ),
                }),
            }
            for item in (report.get("targets") or [])
        ],
        "scroll": report.get("scroll"),
        "resize": report.get("resize"),
        "refresh": report.get("refresh"),
        "inspector_screenshots": [
            {"position": item.get("position"), "scroll": item.get("scroll")}
            for item in (report.get("inspector_screenshots") or [])
        ],
        "clear": report.get("clear"),
        "navigation": report.get("navigation"),
        "tab_switch": report.get("tab_switch"),
        "inspector_checks": report.get("inspector_checks"),
        "inspector_check_failures": report.get("inspector_check_failures"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\nevidence: {args.out_dir.resolve()}")
    return 0 if report.get("complete") else 1


if __name__ == "__main__":
    raise SystemExit(main())
