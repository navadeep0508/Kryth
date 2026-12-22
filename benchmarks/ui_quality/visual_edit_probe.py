"""Phase 4.0.3 — real Visual Style Editing probe.

Drives the running KRYTH desktop app with real Win32 mouse input, selects
elements, edits properties through the real inspector controls, and verifies
the page's computed styles, history, tab isolation and viewport presets.

Run the app first with:

    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
        apps/desktop/src-tauri/target/debug/kryth-desktop.exe

Then:

    rtk python benchmarks/ui_quality/visual_edit_probe.py
"""

from __future__ import annotations

import argparse
import asyncio
from ctypes import wintypes
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.visual_inspector_probe import (  # noqa: E402
    PANEL,
    Page,
    click_mode_button,
    grab_app,
    navigate_with_url_bar,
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
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase403"
TAB_ID = "tab-1"


async def inspector_click(main: Cdp, label: str) -> bool:
    return bool(
        await main.evaluate(
            """
            (() => {
              const panel = document.querySelector('%s');
              if (!panel) return false;
              const btn = panel.querySelector('button[aria-label=' + JSON.stringify(%s) + ']');
              if (!btn) return false;
              btn.click();
              return true;
            })()
            """
            % (PANEL, json.dumps(label))
        )
    )


async def switch_mode(main: Cdp, mode: str) -> bool:
    return bool(
        await main.evaluate(
            """
            (() => {
              const panel = document.querySelector('%s');
              if (!panel) return false;
              const btn = [...panel.querySelectorAll('button')]
                .find((b) => (b.textContent || '').trim() === %s);
              if (!btn) return false;
              btn.click();
              return true;
            })()
            """
            % (PANEL, json.dumps(mode))
        )
    )


async def set_field(main: Cdp, label: str, value: str) -> dict[str, Any]:
    """
    Set a real inspector control through the native setter so React sees the
    change, then commit it (change event for color/select, a separate blur for
    text/number so React has flushed the draft state first).
    """
    body = """
    (() => {
      const panel = document.querySelector('%s');
      if (!panel) return { found: false };
      const el = panel.querySelector('[aria-label=' + JSON.stringify(%s) + ']');
      if (!el) return { found: false };
      const proto = el.tagName === 'SELECT'
        ? window.HTMLSelectElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
      el.focus();
      setter.call(el, %s);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return { found: true, tag: el.tagName, type: el.type || null, value: el.value };
    })()
    """ % (PANEL, json.dumps(label), json.dumps(value))
    result = await main.evaluate(body)
    if not isinstance(result, dict):
        return {"found": False}
    if result.get("tag") != "SELECT" and result.get("type") != "color":
        # React commits text/number fields on blur; dispatch the bubbling
        # focusout event directly so the commit does not depend on OS focus.
        await asyncio.sleep(0.2)
        await main.evaluate(
            """
            (() => {
              const panel = document.querySelector('%s');
              if (!panel) return false;
              const el = panel.querySelector('[aria-label=' + JSON.stringify(%s) + ']');
              if (!el) return false;
              el.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
              el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
              return true;
            })()
            """
            % (PANEL, json.dumps(label))
        )
    return result


async def computed(page: Page, selector: str, prop: str) -> str:
    value = await page.eval(
        "const el = document.querySelector(%s);"
        " return el ? getComputedStyle(el).getPropertyValue(%s) : null;"
        % (json.dumps(selector), json.dumps(prop))
    )
    return (value or "").strip()


async def computed_many(page: Page, selector: str, props: list[str]) -> dict[str, str]:
    result = await page.eval(
        "const el = document.querySelector(%s); if (!el) return null;"
        " const cs = getComputedStyle(el); const out = {};"
        " for (const p of %s) out[p] = cs.getPropertyValue(p);"
        " return out;"
        % (json.dumps(selector), json.dumps(props))
    )
    return result if isinstance(result, dict) else {}


async def wait_computed(
    page: Page, selector: str, prop: str, expected: str, deadline_s: float = 5.0
) -> bool:
    async def check():
        value = await computed(page, selector, prop)
        return bool(value) and value == expected

    return bool(await poll(check, deadline_s=deadline_s, interval=0.15))


async def preview_state(page: Page) -> dict[str, Any]:
    return (
        await page.eval(
            "const s = window.__krythVisual.getState();"
            " return { properties: s.previewProperties, tokens: s.previewTokenCount,"
            " style: s.previewStylePresent, selected: s.selectedTag };"
        )
        or {}
    )


async def inspector_text(main: Cdp) -> dict[str, Any]:
    return (
        await main.evaluate(
            """
            (() => {
              const panel = document.querySelector('%s');
              if (!panel) return { found: false };
              const buttons = [...panel.querySelectorAll('button')]
                .map((b) => (b.getAttribute('aria-label') || b.textContent || '').trim());
              return { found: true, text: panel.innerText, buttons };
            })()
            """
            % PANEL
        )
        or {}
    )


async def run(debug_port: int, fixture_dir: Path, out_dir: Path) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    out_dir.mkdir(parents=True, exist_ok=True)
    win = WinInput()
    app_hwnd = win.find_app_window()
    httpd, base_url = serve(fixture_dir)
    page_url = f"{base_url}/select.html"

    report: dict[str, Any] = {
        "phase": "4.0.3",
        "fixture": str(fixture_dir),
        "page_url": page_url,
        "debug_port": debug_port,
        "input_method": "Win32 SendInput mouse + real React inspector controls",
        "problems": [],
        "screenshots": [],
    }

    def note_shot(name: str, kind: str = "app") -> dict[str, Any]:
        shot = grab_app(win, app_hwnd, out_dir / f"{name}.png")
        report["screenshots"].append({"name": f"{name}.png", "kind": kind, "result": shot})
        return shot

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
                  return { found: false };
                })()
                """
            )
            report["browser_panel_mount"] = mounted
            if not mounted or not mounted.get("found"):
                report["problems"].append("BrowserPanel could not be mounted")
                return report
            await asyncio.sleep(0.5)

            await click_mode_button(main, False)
            await asyncio.sleep(0.5)
            try:
                await main.evaluate(build_invoke_js("browser_close_tab", {"tabId": TAB_ID}))
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.3)

            await navigate_with_url_bar(main, page_url)
            ready = await poll(page.ready, deadline_s=25, interval=0.4)
            report["page_ready"] = bool(ready)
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
            installed = await poll(
                lambda: page.eval(
                    "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                ),
                deadline_s=6,
            )
            report["mode_enabled"] = bool(installed)
            if not installed:
                report["problems"].append("the page never installed Visual Design Mode")
                return report

            # ---- A. heading font size, undo, redo, reset one property ----
            heading = await select_with_real_mouse(win, page, pane_hwnd, "#title")
            await asyncio.sleep(0.6)
            heading_original = await computed_many(
                page, "#title", ["font-size", "color", "margin-bottom"]
            )
            note_shot("heading_before_app")
            report["heading"] = {
                "selected": bool((heading.get("after_click_state") or {}).get("selectedTag")),
                "original": heading_original,
            }

            edit_ok = await switch_mode(main, "Edit")
            await asyncio.sleep(0.3)
            field = await set_field(main, "Font size", "32")
            applied = await wait_computed(page, "#title", "font-size", "32px")
            await asyncio.sleep(0.4)
            state = await preview_state(page)
            inspector = await inspector_text(main)
            note_shot("heading_preview_app")
            await page.shot("heading_preview_page")
            report["heading"].update(
                {
                    "edit_mode": edit_ok,
                    "field": field,
                    "applied": applied,
                    "computed": await computed(page, "#title", "font-size"),
                    "preview": state,
                    "inspector_has_changed": "1 changed" in (inspector.get("text") or ""),
                }
            )

            undo_ok = await inspector_click(main, "Undo preview change")
            undone = await wait_computed(
                page, "#title", "font-size", heading_original.get("font-size", "")
            )
            redo_ok = await inspector_click(main, "Redo preview change")
            redone = await wait_computed(page, "#title", "font-size", "32px")
            reset_ok = await inspector_click(main, "Reset Font size")
            reset = await wait_computed(
                page, "#title", "font-size", heading_original.get("font-size", "")
            )
            report["heading"].update(
                {
                    "undo_clicked": undo_ok,
                    "undo_to_original": undone,
                    "redo_clicked": redo_ok,
                    "redo_to_preview": redone,
                    "reset_clicked": reset_ok,
                    "reset_to_original": reset,
                    "preview_after_reset": await preview_state(page),
                }
            )
            note_shot("heading_reset_app")
            if not (applied and undone and redone and reset):
                report["problems"].append("heading font-size edit/undo/redo/reset did not verify")

            # ---- B. button background, spacing, radius, undo/redo, reset all ----
            await switch_mode(main, "Inspect")
            button = await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            await asyncio.sleep(0.6)
            props = ["background-color", "padding-top", "margin-bottom", "border-top-left-radius"]
            button_original = await computed_many(page, "#primary", props)
            note_shot("button_before_app")
            await switch_mode(main, "Edit")
            await asyncio.sleep(0.3)

            edits = [
                ("Background color", "#dc2626", "background-color", "rgb(220, 38, 38)"),
                ("Padding top", "18", "padding-top", "18px"),
                ("Margin bottom", "24", "margin-bottom", "24px"),
                ("Border radius", "16", "border-top-left-radius", "16px"),
            ]
            edit_results = []
            for label, value, prop, expected in edits:
                result = await set_field(main, label, value)
                ok = await wait_computed(page, "#primary", prop, expected)
                edit_results.append(
                    {
                        "label": label,
                        "field": result,
                        "property": prop,
                        "expected": expected,
                        "actual": await computed(page, "#primary", prop),
                        "ok": ok,
                    }
                )
            report["button"] = {
                "selected": bool((button.get("after_click_state") or {}).get("selectedTag")),
                "original": button_original,
                "edits": edit_results,
                "computed_after": await computed_many(page, "#primary", props),
                "preview": await preview_state(page),
            }
            note_shot("button_preview_app")
            await page.shot("button_preview_page")

            await inspector_click(main, "Undo preview change")
            radius_back = await wait_computed(
                page,
                "#primary",
                "border-top-left-radius",
                button_original.get("border-top-left-radius", ""),
            )
            await inspector_click(main, "Redo preview change")
            radius_again = await wait_computed(
                page, "#primary", "border-top-left-radius", "16px"
            )
            await inspector_click(main, "Reset all preview changes")
            all_reset = True
            for prop, expected in button_original.items():
                if not await wait_computed(page, "#primary", prop, expected):
                    all_reset = False
            report["button"].update(
                {
                    "undo_radius_to_original": radius_back,
                    "redo_radius_to_preview": radius_again,
                    "reset_all_to_original": all_reset,
                    "computed_after_reset": await computed_many(page, "#primary", props),
                    "preview_after_reset": await preview_state(page),
                }
            )
            note_shot("button_reset_app")
            if not all(item["ok"] for item in edit_results):
                report["problems"].append("one or more button edits did not reach the page")
            if not (radius_back and radius_again and all_reset):
                report["problems"].append("button undo/redo/reset-all did not verify")

            # ---- C. clear page ----
            await set_field(main, "Background color", "#dc2626")
            await wait_computed(page, "#primary", "background-color", "rgb(220, 38, 38)")
            await inspector_click(main, "Clear all page previews")
            cleared = await wait_computed(
                page,
                "#primary",
                "background-color",
                button_original.get("background-color", ""),
            )
            cleared_state = await preview_state(page)
            report["clear_page"] = {
                "page_restored": cleared,
                "preview": cleared_state,
            }
            note_shot("button_clear_page_app")
            if not cleared or cleared_state.get("style"):
                report["problems"].append("clear page did not remove every preview rule")

            # ---- D. tab isolation ----
            await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            await asyncio.sleep(0.5)
            await switch_mode(main, "Edit")
            await set_field(main, "Background color", "#2563eb")
            tab1_applied = await wait_computed(
                page, "#primary", "background-color", "rgb(37, 99, 235)"
            )
            tab1_state = await preview_state(page)

            new_tab = await main.evaluate(
                """
                (() => {
                  const btn = document.querySelector('button[aria-label="New browser tab"]');
                  if (!btn) return false;
                  btn.click();
                  return true;
                })()
                """
            )
            await asyncio.sleep(1.0)
            empty_after_tab = await main.evaluate(
                "document.querySelector('%s') ?"
                " document.querySelector('%s').innerText.includes('Click an element in the page')"
                " : false" % (PANEL, PANEL)
            )
            note_shot("tab_switch_app")

            switched_back = await main.evaluate(
                """
                (() => {
                  // Skip the app-level Editor/Browser Preview tabs; the browser
                  // tab bar is the only other role=tab list.
                  const tabs = [...document.querySelectorAll('[role="tab"]')]
                    .filter((t) => !['Editor', 'Browser Preview'].includes((t.textContent || '').trim()));
                  const target = tabs.find((t) => t.getAttribute('aria-selected') === 'false') || tabs[0];
                  if (!target) return false;
                  target.click();
                  return true;
                })()
                """
            )
            await asyncio.sleep(1.2)
            reinstalled = await poll(
                lambda: page.eval(
                    "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                ),
                deadline_s=8,
            )
            reselect = await select_with_real_mouse(win, page, pane_hwnd, "#primary")
            await asyncio.sleep(0.6)
            persisted_bg = await computed(page, "#primary", "background-color")
            inspector_after_switch = await inspector_text(main)
            report["tab_isolation"] = {
                "tab1_applied": tab1_applied,
                "tab1_preview": tab1_state,
                "new_tab_clicked": bool(new_tab),
                "inspector_empty_on_new_tab": bool(empty_after_tab),
                "switched_back": bool(switched_back),
                "reinstalled": bool(reinstalled),
                "reselect": bool((reselect.get("after_click_state") or {}).get("selectedTag")),
                "background_after_return": persisted_bg,
                "preview_persisted": persisted_bg == "rgb(37, 99, 235)",
                "inspector_shows_changed": "changed" in (inspector_after_switch.get("text") or ""),
            }
            if not (
                tab1_applied
                and empty_after_tab
                and report["tab_isolation"]["preview_persisted"]
            ):
                report["problems"].append("tab isolation did not verify")
            await inspector_click(main, "Clear all page previews")
            await asyncio.sleep(0.4)

            # ---- E. responsive viewport presets ----
            await switch_mode(main, "Inspect")
            await asyncio.sleep(0.3)
            original_vp = await page.viewport()
            presets = [(1440, 900), (768, 1024), (390, 844)]
            viewport_records = []
            for width, height in presets:
                clicked = await inspector_click(main, f"Preview viewport {width} × {height}")
                size_ok = await poll(
                    lambda w=width, h=height: page.eval(
                        "return window.innerWidth === %d && window.innerHeight === %d;"
                        % (w, h)
                    ),
                    deadline_s=6,
                    interval=0.2,
                )
                await asyncio.sleep(0.6)
                inner = await page.viewport()
                overflow = await page.eval(
                    "return { scrollWidth: document.documentElement.scrollWidth,"
                    " clientWidth: document.documentElement.clientWidth,"
                    " bodyScrollWidth: document.body.scrollWidth };"
                )
                element_rect = await page.eval(
                    "const el = document.querySelector('#primary'); if (!el) return null;"
                    " const r = el.getBoundingClientRect();"
                    " return { x: r.x, y: r.y, w: r.width, h: r.height,"
                    " vw: window.innerWidth, vh: window.innerHeight,"
                    " inside: r.right > 0 && r.left < window.innerWidth && r.bottom > 0 && r.top < window.innerHeight };"
                )
                rows = await main.evaluate(
                    """
                    (() => {
                      const panel = document.querySelector('%s');
                      if (!panel) return null;
                      const rows = {};
                      panel.querySelectorAll('div').forEach((row) => {
                        const kids = row.children;
                        if (kids.length !== 2) return;
                        if (kids[0].tagName !== 'SPAN' || kids[1].tagName !== 'SPAN') return;
                        const label = (kids[0].textContent || '').trim();
                        const value = kids[1].querySelector('span.font-mono');
                        if (label && value) rows[label] = (value.textContent || '').trim();
                      });
                      return rows;
                    })()
                    """
                    % PANEL
                )
                # Page.captureScreenshot does not answer reliably while a
                # device-metrics override is active, so app screenshots plus
                # the numeric viewport/overflow checks are the evidence here.
                note_shot(f"viewport_{width}x{height}_app")
                viewport_records.append(
                    {
                        "requested": f"{width} × {height}",
                        "clicked": clicked,
                        "size_ok": bool(size_ok),
                        "viewport": inner,
                        "inspector_viewport": (rows or {}).get("Viewport"),
                        "inspector_element": (rows or {}).get("Element"),
                        "overflow": overflow,
                        "element": element_rect,
                        "preview_properties": await preview_state(page),
                    }
                )
            fit = await inspector_click(main, "Fit viewport")
            await asyncio.sleep(0.8)
            fit_viewport = await page.viewport()
            note_shot("viewport_fit_app")
            report["responsive"] = {
                "original": original_vp,
                "presets": viewport_records,
                "fit_clicked": fit,
                "viewport_after_fit": fit_viewport,
            }
            for record in viewport_records:
                if not record["size_ok"]:
                    report["problems"].append(
                        f"viewport preset {record['requested']} did not apply"
                    )
                if record["inspector_viewport"] != record["requested"]:
                    report["problems"].append(
                        f"inspector viewport row did not match {record['requested']}"
                    )

            # ---- F. source-apply boundary ----
            await switch_mode(main, "Edit")
            await asyncio.sleep(0.35)
            await main.evaluate(
                "(() => { const p = document.querySelector('%s');"
                " const b = p && p.querySelector('.overflow-y-auto');"
                " if (b) b.scrollTop = 0; return true; })()" % PANEL
            )
            await asyncio.sleep(0.25)
            note_shot("edit_history_top_app")
            source = await inspector_text(main)
            report["source_apply"] = {
                "apply_control_present": any(
                    "apply" in str(button).lower() for button in (source.get("buttons") or [])
                ),
                "inspector_note_present": "Source apply is unavailable"
                in (source.get("text") or ""),
                "mapping": "unavailable",
                "reason": (
                    "No reliable DOM-to-source mapping: the embedded WebView2 exposes no "
                    "source-map-aware node info, React debug sources are not enabled, and "
                    "the project has no AST/component index that links a selector to a file."
                ),
            }
            if report["source_apply"]["apply_control_present"]:
                report["problems"].append("an Apply control exists without a verified mapping")

            report["final_preview"] = await preview_state(page)
    finally:
        httpd.shutdown()
        httpd.server_close()
        report["complete"] = not report["problems"]
        (out_dir / "edit_report.json").write_text(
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
        "heading": report.get("heading"),
        "button": {
            "original": (report.get("button") or {}).get("original"),
            "edits": (report.get("button") or {}).get("edits"),
            "undo_radius_to_original": (report.get("button") or {}).get(
                "undo_radius_to_original"
            ),
            "redo_radius_to_preview": (report.get("button") or {}).get(
                "redo_radius_to_preview"
            ),
            "reset_all_to_original": (report.get("button") or {}).get(
                "reset_all_to_original"
            ),
        },
        "clear_page": report.get("clear_page"),
        "tab_isolation": report.get("tab_isolation"),
        "responsive": report.get("responsive"),
        "source_apply": report.get("source_apply"),
        "screenshots": len(report.get("screenshots") or []),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\nevidence: {args.out_dir.resolve()}")
    return 0 if report.get("complete") else 1


if __name__ == "__main__":
    raise SystemExit(main())
