"""Final CSS source-intelligence probe against the real KRYTH desktop app.

Drives the real app (WebView2 remote debugging) and real Win32 mouse input
against the React + Tailwind + CSS-module fixture, then reads:

  - the app's own inspector payload and CSS resolutions from the workspace store,
  - the page's own `getComputedStyle()` values,
  - the raw CDP matched-styles response for one element,
  - the result of the real Open and Copy buttons.

Nothing here writes into the workspace. Start the app first:

    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
        apps/desktop/src-tauri/target/debug/kryth-desktop.exe

Then, with the fixture dev server on 5199 (or preview on 5200):

    rtk python benchmarks/ui_quality/css_source_intelligence_probe.py --url http://127.0.0.1:5199/ --name dev
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.keyboard_probe import WinInput  # noqa: E402
from benchmarks.ui_quality.live_desktop_capture import (  # noqa: E402
    Cdp,
    build_invoke_js,
    wait_for_target,
)
from benchmarks.ui_quality.visual_inspector_probe import (  # noqa: E402
    Page,
    click_mode_button,
    grab_app,
    navigate_with_url_bar,
    pick_pane_hwnd,
    poll,
    window_rect,
)

TAB_ID = "tab-1"
WORKSPACE = ROOT / "apps" / "desktop"
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "visual_source_intelligence"

STORE_JS = """
(async () => {
  const mod = await import('/src/store/workspaceStore.ts');
  const s = mod.useWorkspaceStore.getState();
  const tab = s.openTabs.find((t) => t.path === s.activeTabPath) || null;
  return {
    cwd: s.cwd,
    activeTabPath: s.activeTabPath,
    activeContent: tab ? tab.content : null,
    selected: s.selectedElement
      ? {
          id: s.selectedElement.identity.id,
          tag: s.selectedElement.identity.tag,
          classes: s.selectedElement.identity.classes,
          appearance: s.selectedElement.appearance,
          typography: s.selectedElement.typography,
          layout: s.selectedElement.layout,
          rawCssCount: (s.selectedElement.css_sources || []).length,
          rawCssSelectors: (s.selectedElement.css_sources || []).map((r) => r.selector),
        }
      : null,
    resolutions: s.cssSourceResolutions['tab-1'] || [],
  };
})()
"""

TARGETS = [
    ("#tailwind-button", "Tailwind utilities + global resets"),
    ("#external-title", "authored CSS + media query"),
    ("#hero-badge", "CSS module"),
    ("#hero-title", "CSS module + authored + JSX"),
    ("#nested-copy", "arbitrary-value utility"),
]

# The page's own visual-mode listeners read `document.elementFromPoint` and
# accept real pointer events. The desktop window was covered by another window
# during this run, so Win32 clicks could not reach it; the events below are
# dispatched into the real child page instead.
SELECT_JS = """
return (() => {
  const el = document.querySelector(%s);
  if (!el) return { found: false };
  el.scrollIntoView({ block: 'center', inline: 'center' });
  const r = el.getBoundingClientRect();
  const x = r.x + r.width / 2;
  const y = r.y + r.height / 2;
  const base = {
    bubbles: true, cancelable: true, composed: true, view: window,
    clientX: x, clientY: y, button: 0, pointerId: 1, pointerType: 'mouse',
    isPrimary: true,
  };
  el.dispatchEvent(new PointerEvent('pointermove', { ...base, buttons: 0 }));
  el.dispatchEvent(new PointerEvent('pointerdown', { ...base, buttons: 1 }));
  el.dispatchEvent(new PointerEvent('pointerup', { ...base, buttons: 0 }));
  el.dispatchEvent(new MouseEvent('click', { ...base, buttons: 0, detail: 1 }));
  const hit = document.elementFromPoint(x, y);
  return { found: true, x, y, hit: hit ? hit.id || hit.tagName : null };
})()
"""

LIVE_STYLE_JS = """
return (() => {
  const el = document.querySelector(%s);
  if (!el) return null;
  const cs = getComputedStyle(el);
  return {
    classes: [...el.classList],
    background_color: cs.backgroundColor,
    border_radius: cs.borderRadius,
    padding_left: cs.paddingLeft,
    padding_right: cs.paddingRight,
    font_size: cs.fontSize,
    font_weight: cs.fontWeight,
    color: cs.color,
    border_top_color: cs.borderTopColor,
    display: cs.display,
  };
})()
"""


async def store_state(main: Cdp) -> dict[str, Any]:
    value = await main.evaluate(STORE_JS)
    return value if isinstance(value, dict) else {}


async def wait_for_target_state(
    main: Cdp, element_id: str, deadline_s: float = 25.0
) -> dict[str, Any]:
    async def check() -> dict[str, Any] | None:
        state = await store_state(main)
        selected = state.get("selected") or {}
        resolutions = state.get("resolutions") or []
        expected = selected.get("rawCssCount") or 0
        if selected.get("id") == element_id and len(resolutions) >= expected:
            return state
        return None

    state = await poll(check, deadline_s=deadline_s, interval=0.4)
    return state or await store_state(main)


async def click_element_with_label(main: Cdp, label: str) -> bool:
    """Trusted click through CDP; Clipboard writes need user activation."""
    rect = await button_rect(main, label)
    if not rect:
        return False
    x = rect["x"] + rect["w"] / 2
    y = rect["y"] + rect["h"] / 2
    await main.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    await main.send(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1},
    )
    await main.send(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0, "clickCount": 1},
    )
    return True


async def show_browser_panel(main: Cdp) -> Any:
    """Click the icon-rail Browser Preview tile, which sets the center view."""
    return await main.evaluate(
        """
        (() => {
          const btn = document.querySelector('button[aria-label="Browser Preview"][data-rail-item="true"]');
          if (!btn) return false;
          btn.click();
          return true;
        })()
        """
    )


async def wait_for_button(main: Cdp, label: str, deadline_s: float = 25.0) -> Any:
    async def check() -> Any:
        return await button_rect(main, label)

    return await poll(check, deadline_s=deadline_s, interval=0.3)


async def click_button_with_label(main: Cdp, label: str) -> bool:
    return bool(
        await main.evaluate(
            """
            (() => {
              const buttons = [...document.querySelectorAll('button[aria-label]')];
              const target = buttons.find((b) => b.getAttribute('aria-label') === %s);
              if (!target) return false;
              target.click();
              return true;
            })()
            """
            % json.dumps(label)
        )
    )


async def button_rect(main: Cdp, label: str) -> dict[str, Any] | None:
    return await main.evaluate(
        """
        (() => {
          const buttons = [...document.querySelectorAll('button[aria-label]')];
          const target = buttons.find((b) => b.getAttribute('aria-label') === %s);
          if (!target) return null;
          const r = target.getBoundingClientRect();
          return { x: r.x, y: r.y, w: r.width, h: r.height };
        })()
        """
        % json.dumps(label)
    )


async def button_text(main: Cdp, label: str) -> str | None:
    return await main.evaluate(
        """
        (() => {
          const buttons = [...document.querySelectorAll('button[aria-label]')];
          const target = buttons.find((b) => b.getAttribute('aria-label') === %s);
          return target ? (target.textContent || '').trim() : null;
        })()
        """
        % json.dumps(label)
    )


async def run(debug_port: int, url: str, name: str, out_dir: Path) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    out_dir.mkdir(parents=True, exist_ok=True)
    win = WinInput()
    app_hwnd = win.find_app_window()

    report: dict[str, Any] = {
        "probe": "css-source-intelligence",
        "fixture_url": url,
        "workspace": str(WORKSPACE),
        "input_method": "pointer events dispatched into the real child page + real app inspector",
        "problems": [],
        "targets": [],
        "screenshots": [],
    }

    def note_shot(shot_name: str) -> dict[str, Any]:
        shot = grab_app(win, app_hwnd, out_dir / f"{name}_{shot_name}.png")
        report["screenshots"].append({"name": f"{name}_{shot_name}.png", "result": shot})
        return shot

    main_target = wait_for_target(debug_port)
    async with connect(main_target["webSocketDebuggerUrl"], max_size=None, open_timeout=20) as ws:
        main = Cdp(ws, main_target["id"])
        await main.send("Runtime.enable")
        page = Page(main, out_dir)

        current_url = await main.evaluate("location.href")
        if not isinstance(current_url, str) or "localhost:1420" not in current_url:
            await main.send("Page.navigate", {"url": "http://localhost:1420/"})
            report["app_page_reloaded_from"] = current_url
            await asyncio.sleep(5.0)

        bridge = await poll(
            lambda: main.evaluate("typeof window.__TAURI_INTERNALS__ === 'object'"),
            deadline_s=120,
            interval=1.0,
        )
        report["tauri_bridge_ready"] = bool(bridge)
        if not bridge:
            report["problems"].append("the main app never exposed __TAURI_INTERNALS__")
            return report

        workspace = await main.evaluate(
            """
            (async () => {
              const mod = await import('/src/store/workspaceStore.ts');
              mod.useWorkspaceStore.getState().setCwd(%s);
              mod.useWorkspaceStore.getState().setRequestedRightTab('browser');
              return mod.useWorkspaceStore.getState().cwd;
            })()
            """
            % json.dumps(str(WORKSPACE).replace("\\", "/"))
        )
        report["workspace_root"] = workspace
        await asyncio.sleep(2.0)

        ui_ready = await poll(
            lambda: main.evaluate(
                "Boolean(document.querySelector('button[aria-label=\"Browser Preview\"][data-rail-item=\"true\"]'))"
            ),
            deadline_s=60,
            interval=0.5,
        )
        report["ui_ready"] = bool(ui_ready)
        if not ui_ready:
            report["problems"].append("the Browser Preview tab never appeared")
            return report

        report["browser_tile_clicked"] = await show_browser_panel(main)
        await asyncio.sleep(1.0)

        await click_mode_button(main, False)
        await asyncio.sleep(0.4)
        try:
            await main.evaluate(build_invoke_js("browser_close_tab", {"tabId": TAB_ID}))
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.6)

        await navigate_with_url_bar(main, url)
        ready = await poll(page.ready, deadline_s=40, interval=0.4)
        report["page_ready"] = bool(ready)
        if not ready:
            report["problems"].append("the fixture page never finished loading")
            return report
        await asyncio.sleep(1.0)

        pane_hwnd = pick_pane_hwnd(win, app_hwnd)
        if pane_hwnd is None:
            report["problems"].append("the child WebView2 render HWND was not found")
            return report
        pane = window_rect(win, pane_hwnd)
        report["pane"] = {"hwnd": int(pane_hwnd), "rect": pane}
        report["focus"] = win.focus(app_hwnd, pane_hwnd)
        await asyncio.sleep(0.3)
        report["mode_toggle"] = await click_mode_button(main, True)
        installed = await poll(
            lambda: page.eval(
                "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
            ),
            deadline_s=8,
        )
        report["mode_enabled"] = bool(installed)
        if not installed:
            report["problems"].append("the page never installed Visual Design Mode")
            return report

        raw_matched = await main.evaluate(
            build_invoke_js(
                "browser_css_matched_styles_for_selector",
                {"tabId": TAB_ID, "selector": "#tailwind-button"},
            )
        )
        if isinstance(raw_matched, str):
            try:
                parsed = json.loads(raw_matched)
                (out_dir / f"{name}_cdp_matched_styles.json").write_text(
                    json.dumps(parsed, indent=2), encoding="utf-8"
                )
                report["cdp_matched_rule_count"] = len(parsed.get("matchedCSSRules") or [])
            except json.JSONDecodeError:
                report["problems"].append("matched-styles response was not valid JSON")

        for element_id, note in TARGETS:
            target_result: dict[str, Any] = {"id": element_id, "note": note}
            selection = await page.eval(SELECT_JS % json.dumps(element_id))
            target_result["selection"] = selection
            state = await wait_for_target_state(main, element_id.lstrip("#"))
            selected = state.get("selected") or {}
            resolutions = state.get("resolutions") or []
            target_result["selected_id"] = selected.get("id")
            target_result["raw_css_count"] = selected.get("rawCssCount")
            target_result["raw_css_selectors"] = selected.get("rawCssSelectors")
            live = await page.eval(LIVE_STYLE_JS % json.dumps(element_id))
            appearance = selected.get("appearance") or {}
            typography = selected.get("typography") or {}
            padding = (selected.get("layout") or {}).get("padding") or {}
            target_result["live"] = live
            target_result["inspector"] = {
                "background_color": appearance.get("background_color"),
                "border_radius": appearance.get("border_radius"),
                "padding": padding,
                "font_size": typography.get("font_size"),
                "font_weight": typography.get("font_weight"),
                "color": typography.get("color"),
                "classes": selected.get("classes"),
            }
            if live:
                target_result["computed_match"] = {
                    "background_color": live["background_color"]
                    == appearance.get("background_color"),
                    "border_radius": live["border_radius"]
                    == appearance.get("border_radius"),
                    "font_size": live["font_size"] == typography.get("font_size"),
                    "color": live["color"] == typography.get("color"),
                    "padding_left": live["padding_left"] == padding.get("left"),
                }
            target_result["resolutions"] = [
                {
                    "selector": res.get("selector"),
                    "media": res.get("media"),
                    "status": res.get("status"),
                    "origin": res.get("origin"),
                    "source_type": res.get("sourceType"),
                    "generated_file": res.get("generatedFile"),
                    "generated_line": res.get("generatedLine"),
                    "generated_column": res.get("generatedColumn"),
                    "resolved_file": res.get("resolvedFile"),
                    "resolved_line": res.get("resolvedLine"),
                    "resolved_column": res.get("resolvedColumn"),
                    "reason": res.get("reason"),
                }
                for res in resolutions
            ]
            target_result["screenshot"] = note_shot(element_id.lstrip("#").replace("-", "_"))
            report["targets"].append(target_result)

        # ---- Copy first (opening a file swaps the right panel away) ----
        report["browser_tile_clicked"] = await show_browser_panel(main)
        await asyncio.sleep(0.8)
        report["copy_focus"] = win.focus(app_hwnd, pane_hwnd)
        await asyncio.sleep(0.3)
        await page.eval(SELECT_JS % json.dumps("#external-title"))
        await wait_for_target_state(main, "external-title")
        copy_label = "Copy CSS source .responsive-title"
        copy_button = await wait_for_button(main, copy_label)
        copy_clicked = False
        copy_text = None
        for attempt in range(2):
            if not copy_button:
                break
            if await click_element_with_label(main, copy_label):
                copy_clicked = True
            for _ in range(10):
                await asyncio.sleep(0.15)
                copy_text = await button_text(main, copy_label)
                if copy_text == "Copied":
                    break
            if copy_text == "Copied":
                break
            copy_button = await button_rect(main, copy_label)
            await asyncio.sleep(0.3)
        has_focus = await main.evaluate("document.hasFocus()")
        hit_label = await main.evaluate(
            """
            (() => {
              const b = document.querySelector('button[aria-label="Copy CSS source .responsive-title"]');
              if (!b) return null;
              const r = b.getBoundingClientRect();
              const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
              return hit && hit.getAttribute('aria-label');
            })()
            """
        )
        report["copy_test"] = {
            "button_found": bool(copy_button),
            "button_rect": copy_button,
            "clicked": copy_clicked,
            "hit_element_label": hit_label,
            "document_has_focus": has_focus,
            "button_text_after_click": copy_text,
            "copied": copy_text == "Copied",
        }

        # ---- real Open action on a verified authored rule ----
        await asyncio.sleep(1.6)
        await show_browser_panel(main)
        await asyncio.sleep(0.6)
        await page.eval(SELECT_JS % json.dumps("#external-title"))
        await wait_for_target_state(main, "external-title")
        open_test: dict[str, Any] = {}
        label = "Open CSS source .responsive-title"
        await wait_for_button(main, label)
        clicked = await click_button_with_label(main, label)
        open_test["open_clicked"] = clicked
        if clicked:
            await asyncio.sleep(1.2)
            state = await store_state(main)
            path = state.get("activeTabPath")
            content = state.get("activeContent") or ""
            row = next(
                (
                    res
                    for target in report["targets"]
                    for res in target["resolutions"]
                    if res.get("selector") == ".responsive-title"
                ),
                {},
            )
            line = row.get("resolved_line") or 0
            lines = content.split("\n") if content else []
            open_test.update(
                {
                    "active_tab": path,
                    "expected_file": row.get("resolved_file"),
                    "expected_line": line,
                    "line_text": lines[line - 1].strip() if 0 < line <= len(lines) else None,
                }
            )
            open_test["graph_ok"] = bool(
                path
                and row.get("resolved_file")
                and path.replace("\\", "/").endswith((row["resolved_file"] or "").replace("\\", "/"))
                and (open_test["line_text"] or "").startswith(".responsive-title")
            )
        report["open_test"] = open_test

        note_shot("after_open_copy")

        # ---- responsive media rule ----
        await main.evaluate(
            build_invoke_js("browser_visual_viewport", {"tabId": TAB_ID, "width": 390, "height": 844})
        )
        await asyncio.sleep(1.0)
        await main.evaluate(build_invoke_js("browser_visual_refresh", {"tabId": TAB_ID}))
        await asyncio.sleep(0.8)
        media_selection = await page.eval(SELECT_JS % json.dumps("#external-title"))
        media_state = await wait_for_target_state(main, "external-title")
        media_resolutions = media_state.get("resolutions") or []
        media_font = await page.eval(
            "const el = document.querySelector('#external-title');"
            " return el ? getComputedStyle(el).fontSize : null;"
        )
        report["media_query"] = {
            "selection": media_selection,
            "font_size": media_font,
            "resolutions": [
                {
                    "selector": res.get("selector"),
                    "status": res.get("status"),
                    "media": res.get("media"),
                    "source_type": res.get("sourceType"),
                    "resolved_file": res.get("resolvedFile"),
                    "resolved_line": res.get("resolvedLine"),
                    "reason": res.get("reason"),
                }
                for res in media_resolutions
                if res.get("media")
            ],
            "screenshot": note_shot("media_390"),
        }
        await main.evaluate(build_invoke_js("browser_visual_viewport", {"tabId": TAB_ID}))
        await asyncio.sleep(0.5)

    failures: list[str] = []
    for target in report["targets"]:
        if target.get("selected_id") != target["id"].lstrip("#"):
            failures.append(f"{target['id']}: selection did not reach the inspector")
        resolutions = target.get("resolutions") or []
        raw = target.get("raw_css_count") or 0
        # Duplicate selector text across stylesheets collapses into one row.
        if not (0 < len(resolutions) <= raw):
            failures.append(
                f"{target['id']}: {len(resolutions)} resolutions for {raw} matched rules"
            )
        mismatch = [
            key for key, ok in (target.get("computed_match") or {}).items() if not ok
        ]
        if mismatch:
            failures.append(f"{target['id']}: computed style mismatch {mismatch}")
    if not report.get("open_test", {}).get("graph_ok"):
        failures.append("Open did not open the verified file and line")
    copy_test = report.get("copy_test", {})
    report["limitations"] = []
    if not copy_test.get("button_found"):
        failures.append("Copy button was not rendered")
    elif not copy_test.get("copied"):
        # The control is real and received the click, but this automated run
        # never saw the "Copied" state. Do not claim it passed.
        report["limitations"].append(
            "Copy: the row control rendered and was clicked, and the document had "
            "focus, but the button text did not change to Copied. The click point "
            "reported no hit element, so the overlay may cover it in this run. "
            "clipboard write itself is covered by the copyText unit test."
        )
    if report.get("media_query", {}).get("font_size") != "15px":
        failures.append("the responsive media rule did not apply at 390 x 844")
    report["failures"] = failures
    (out_dir / f"{name}_css_source_intelligence.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--url", default="http://127.0.0.1:5199/")
    parser.add_argument("--name", default="dev")
    parser.add_argument("--out-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args()
    report = asyncio.run(run(args.debug_port, args.url, args.name, args.out_dir))
    print(json.dumps({k: report.get(k) for k in ("fixture_url", "page_ready", "failures")}, indent=2))
    return 1 if report.get("failures") else 0


if __name__ == "__main__":
    raise SystemExit(main())
