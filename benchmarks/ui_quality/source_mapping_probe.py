"""Phase 4.0.4 — real source-mapping probe.

Drives the running KRYTH desktop app with real Win32 mouse input against the
React + Tailwind + CSS-module fixture, then compares every reported source
location with the real repository file. Also checks a page without React.

Prerequisites:
    # fixture dev server (Vite, annotated JSX)
    cd apps/desktop
    rtk npx vite --config fixtures/source_mapping/vite.config.mjs
    # app with the child WebView2 debug port
    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
        apps/desktop/src-tauri/target/debug/kryth-desktop.exe

Then:
    rtk python benchmarks/ui_quality/source_mapping_probe.py
"""

from __future__ import annotations

import argparse
import asyncio
from ctypes import wintypes
import json
import sys
import time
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

FIXTURE_ROOT = ROOT / "apps" / "desktop" / "fixtures" / "source_mapping"
STATIC_DIR = ROOT / "benchmarks" / "ui_quality" / "fixtures" / "visual_selection"
EVIDENCE_DIR = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase404"
TAB_ID = "tab-1"

# name, selector, expected source file (suffix), element tag, note
TARGETS = [
    ("heading", "#hero-title", "src/Hero.tsx", "h1", "React heading"),
    ("nested", "#nested-strong", "src/Hero.tsx", "strong", "nested component"),
    ("tailwind", "#tailwind-button", "src/App.tsx", "button", "Tailwind button"),
    ("css_module", "#hero-badge", "src/Hero.tsx", "span", "CSS module element"),
    ("css_variable", "#inline-style", "src/App.tsx", "p", "inline CSS variable"),
    ("media_query", "#external-title", "src/App.tsx", "h3", "media-query element"),
    ("image", "#fixture-image", "src/App.tsx", "img", "image"),
    ("external_card", "#external-card", "src/App.tsx", "div", "external stylesheet"),
]


async def source_panel(main: Cdp) -> dict[str, Any]:
    return (
        await main.evaluate(
            """
            (() => {
              const panel = document.querySelector('%s');
              if (!panel) return { found: false };
              const status = panel.querySelector('[data-testid="source-status"]');
              const location = panel.querySelector('[data-testid="source-location"]');
              return {
                found: true,
                status: status ? (status.textContent || '').trim() : null,
                location: location ? (location.textContent || '').trim() : null,
              };
            })()
            """
            % PANEL
        )
        or {}
    )


async def wait_source(main: Cdp, deadline_s: float = 6.0) -> dict[str, Any]:
    async def check():
        state = await source_panel(main)
        return state if state.get("status") and state["status"] != "partial" else None

    return await poll(check, deadline_s=deadline_s, interval=0.15) or await source_panel(main)


async def selection_payload(page: Page) -> dict[str, Any] | None:
    return await page.eval("return window.__krythVisual.getState().lastSelection;")


def check_against_file(source: dict[str, Any], tag: str) -> dict[str, Any]:
    """Compare a reported location with the real file. Never used by the app."""
    reported = str(source.get("file") or "")
    path = Path(reported)
    info: dict[str, Any] = {
        "reported_file": reported,
        "file_exists": path.is_file(),
        "line": source.get("line"),
        "column": source.get("column"),
        "tag": tag,
    }
    if not path.is_file():
        return info
    lines = path.read_text(encoding="utf-8").splitlines()
    line = int(source.get("line") or 0)
    info["line_in_range"] = 1 <= line <= len(lines)
    info["line_text"] = lines[line - 1].strip() if info["line_in_range"] else None
    if info["line_in_range"]:
        lo = max(0, line - 3)
        hi = min(len(lines), line + 2)
        info["tag_found_near_line"] = any(
            f"<{tag.lower()}" in text.lower() for text in lines[lo:hi]
        )
    return info


async def select_target(
    win: WinInput,
    main: Cdp,
    page: Page,
    pane_hwnd: int,
    name: str,
    selector: str,
    expected_file: str,
    tag: str,
    note: str,
    out_dir: Path,
) -> dict[str, Any]:
    started = time.monotonic()
    record = await select_with_real_mouse(win, page, pane_hwnd, selector)
    check_selected = lambda: page.eval(
        "const s = window.__krythVisual.getState().lastSelection;"
        " return Boolean(s && s.identity && s.identity.selector === %s);"
        % json.dumps(selector)
    )
    selected = await poll(check_selected, deadline_s=4, interval=0.05)
    if not selected:
        # A click can land before the first paint settles; retry once.
        record = await select_with_real_mouse(win, page, pane_hwnd, selector)
        selected = await poll(check_selected, deadline_s=6, interval=0.05)
    click_ms = round((time.monotonic() - started) * 1000, 1)
    await asyncio.sleep(0.5)
    payload = await selection_payload(page) or {}
    panel = await wait_source(main)
    selected_tag = (payload.get("identity") or {}).get("tag") or tag
    file_check = (
        check_against_file(payload.get("source") or {}, selected_tag)
        if payload.get("source")
        else None
    )
    fiber = payload.get("fiber_source") or None

    # Keep the Source section visible in the screenshot.
    await main.evaluate(
        """
        (() => {
          const panel = document.querySelector('%s');
          if (!panel) return false;
          const body = panel.querySelector('.overflow-y-auto');
          if (body) body.scrollTop = 0;
          return true;
        })()
        """
        % PANEL
    )
    await asyncio.sleep(0.2)
    shot = grab_app(win, app_hwnd := win.find_app_window(), out_dir / f"source_{name}_app.png")

    result = {
        "name": name,
        "note": note,
        "selector": selector,
        "selected_tag": selected_tag,
        "expected_tag": tag,
        "found": bool(record.get("found")),
        "selected": bool(selected),
        "click_to_selection_ms": click_ms,
        "annotation": payload.get("source"),
        "fiber_source": fiber,
        "component": payload.get("component"),
        "css_sources": payload.get("css_sources") or [],
        "expected_file_suffix": expected_file,
        "file_check": file_check,
        "reported_matches_expected": bool(
            (payload.get("source") or {}).get("file", "").replace("\\", "/").endswith(expected_file)
        ),
        "inspector": panel,
        "screenshot": shot,
    }
    return result


async def run(debug_port: int, url: str, out_dir: Path) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    out_dir.mkdir(parents=True, exist_ok=True)
    win = WinInput()
    app_hwnd = win.find_app_window()

    report: dict[str, Any] = {
        "phase": "4.0.4",
        "fixture_url": url,
        "fixture_root": str(FIXTURE_ROOT),
        "debug_port": debug_port,
        "input_method": "Win32 SendInput mouse + real app inspector",
        "problems": [],
        "screenshots": [],
        "targets": [],
    }

    def note_shot(name: str) -> dict[str, Any]:
        shot = grab_app(win, app_hwnd, out_dir / f"{name}.png")
        report["screenshots"].append({"name": f"{name}.png", "result": shot})
        return shot

    httpd = None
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

            # Point the app at the repository that contains the fixture, the
            # same state the File > Open Repository action produces. Do this
            # before mounting the browser panel: a workspace change remounts
            # the app shell.
            workspace = await main.evaluate(
                """
                (async () => {
                  const mod = await import('/src/store/workspaceStore.ts');
                  mod.useWorkspaceStore.getState().setCwd(%s);
                  mod.useWorkspaceStore.getState().setRequestedRightTab('browser');
                  return mod.useWorkspaceStore.getState().cwd;
                })()
                """
                % json.dumps(str(ROOT).replace("\\", "/"))
            )
            report["workspace_root"] = workspace
            await asyncio.sleep(2.0)

            ui_ready = await poll(
                lambda: main.evaluate(
                    "[...document.querySelectorAll('[role=\"tab\"]')]"
                    ".some((t) => (t.textContent || '').trim() === 'Browser Preview')"
                ),
                deadline_s=60,
                interval=0.5,
            )
            report["ui_ready"] = bool(ui_ready)
            if not ui_ready:
                report["problems"].append("the Browser Preview tab never appeared")
                return report

            mounted = await main.evaluate(
                """
                (() => {
                  const tabs = [...document.querySelectorAll('[role="tab"]')];
                  const tab = tabs.find((t) => (t.textContent || '').trim() === 'Browser Preview');
                  if (tab) { tab.click(); return true; }
                  return false;
                })()
                """
            )
            report["browser_panel_mount"] = bool(mounted)
            await asyncio.sleep(1.0)

            await click_mode_button(main, False)
            await asyncio.sleep(0.4)
            try:
                await main.evaluate(build_invoke_js("browser_close_tab", {"tabId": TAB_ID}))
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.3)

            await navigate_with_url_bar(main, url)
            ready = await poll(page.ready, deadline_s=30, interval=0.4)
            report["page_ready"] = bool(ready)
            if not ready:
                report["problems"].append("the fixture page never finished loading")
                return report
            await asyncio.sleep(0.8)

            # Page-side facts before selection.
            annotation_count = await page.eval(
                "document.querySelectorAll('[data-kryth-source]').length"
            )
            annotation_bytes = await page.eval(
                "[...document.querySelectorAll('[data-kryth-source]')]"
                ".reduce((sum, n) => sum + (n.getAttribute('data-kryth-source') || '').length, 0)"
            )
            heap = await page.eval(
                "performance.memory ? performance.memory.usedJSHeapSize : null"
            )
            report["page_facts"] = {
                "url": await page.eval("location.href"),
                "title": await page.eval("document.title"),
                "annotations": annotation_count,
                "annotation_bytes": annotation_bytes,
                "heap": heap,
            }

            pane_hwnd = pick_pane_hwnd(win, app_hwnd)
            if pane_hwnd is None:
                report["problems"].append("the child WebView2 render HWND was not found")
                return report
            pane = window_rect(win, pane_hwnd)
            report["pane"] = {"hwnd": int(pane_hwnd), "rect": pane}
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

            # ---- real mouse selection for each annotated target ----
            for name, selector, expected_file, tag, note in TARGETS:
                target = await select_target(
                    win, main, page, pane_hwnd, name, selector, expected_file, tag, note, out_dir
                )
                report["targets"].append(target)
                report["screenshots"].append(
                    {"name": f"source_{name}_app.png", "result": target.pop("screenshot")}
                )
                report["problems"].extend(
                    [
                        f"{name}: no annotation"
                        for _ in [0]
                        if not target.get("annotation")
                    ]
                )
                if target.get("inspector", {}).get("status") != "verified":
                    report["problems"].append(
                        f"{name}: inspector status is {target.get('inspector', {}).get('status')!r}, expected 'verified'"
                    )
                if target.get("file_check") and not target["file_check"].get("tag_found_near_line"):
                    report["problems"].append(
                        f"{name}: the reported line does not contain <{tag}>"
                    )
                if not target.get("reported_matches_expected"):
                    report["problems"].append(
                        f"{name}: reported file does not end with {expected_file}"
                    )

            # ---- media query at 390 x 844 ----
            viewport_result = await main.evaluate(
                build_invoke_js(
                    "browser_visual_viewport",
                    {"tabId": TAB_ID, "width": 390, "height": 844},
                )
            )
            await asyncio.sleep(1.2)
            await main.evaluate(
                build_invoke_js("browser_visual_refresh", {"tabId": TAB_ID})
            )
            await asyncio.sleep(0.9)
            media_payload = await selection_payload(page) or {}
            media_font = await page.eval(
                "const el = document.querySelector('#external-title');"
                " return el ? getComputedStyle(el).fontSize : null;"
            )
            media_css = [
                entry
                for entry in (media_payload.get("css_sources") or [])
                if entry.get("media")
            ]
            report["media_query"] = {
                "viewport_result": viewport_result,
                "viewport": await page.viewport(),
                "font_size": media_font,
                "media_rules": media_css,
                "annotation": media_payload.get("source"),
                "screenshot": note_shot("source_media_390_app"),
            }
            if media_font != "15px":
                report["problems"].append("media query did not apply at 390 x 844")
            if not media_css:
                report["problems"].append("no CSS rule with a media condition was reported")

            await main.evaluate(
                build_invoke_js("browser_visual_viewport", {"tabId": TAB_ID})
            )
            await asyncio.sleep(0.6)

            # ---- extraction microbenchmark ----
            annotated_ms = await page.eval(
                "(() => { const el = document.querySelector('#hero-title');"
                " if (!el || !window.__krythVisual) return null;"
                " const t0 = performance.now();"
                " for (let i = 0; i < 100; i += 1) window.__krythVisual.extractElementData(el);"
                " return Number(((performance.now() - t0) / 100).toFixed(3)); })()"
            )
            report["microbenchmark"] = {"annotated_ms": annotated_ms}

            # ---- page without React / without annotations ----
            httpd, static_base = serve(STATIC_DIR)
            await click_mode_button(main, False)
            await asyncio.sleep(0.3)
            await navigate_with_url_bar(main, f"{static_base}/select.html")
            static_ready = await poll(page.ready, deadline_s=25, interval=0.4)
            await asyncio.sleep(1.0)
            await click_mode_button(main, True)
            await asyncio.sleep(0.8)
            static_installed = await poll(
                lambda: page.eval(
                    "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                ),
                deadline_s=5,
            )
            if not static_installed:
                await click_mode_button(main, False)
                await asyncio.sleep(0.4)
                await click_mode_button(main, True)
                await asyncio.sleep(0.8)
                static_installed = await poll(
                    lambda: page.eval(
                        "return Boolean(window.__krythVisual && window.__krythVisual.getState().installed);"
                    ),
                    deadline_s=6,
                )
            static_record = await select_with_real_mouse(win, page, pane_hwnd, "#title")
            static_selected = await poll(
                lambda: page.eval(
                    "const s = window.__krythVisual.getState().lastSelection;"
                    " return Boolean(s && s.identity && s.identity.selector === '#title');"
                ),
                deadline_s=4,
                interval=0.05,
            )
            if not static_selected:
                static_record = await select_with_real_mouse(win, page, pane_hwnd, "#title")
                static_selected = await poll(
                    lambda: page.eval(
                        "const s = window.__krythVisual.getState().lastSelection;"
                        " return Boolean(s && s.identity && s.identity.selector === '#title');"
                    ),
                    deadline_s=6,
                    interval=0.05,
                )
            await asyncio.sleep(0.8)
            static_payload = await selection_payload(page) or {}
            static_panel = await source_panel(main)
            static_micro = await page.eval(
                "(() => { const el = document.querySelector('#title');"
                " if (!el || !window.__krythVisual) return null;"
                " const t0 = performance.now();"
                " for (let i = 0; i < 100; i += 1) window.__krythVisual.extractElementData(el);"
                " return Number(((performance.now() - t0) / 100).toFixed(3)); })()"
            )
            static_micro = {"annotated_ms": static_micro}
            report["static_page"] = {
                "ready": bool(static_ready),
                "installed": bool(static_installed),
                "selected": bool(static_selected),
                "found": bool(static_record.get("found")),
                "annotation": static_payload.get("source"),
                "fiber_source": static_payload.get("fiber_source"),
                "component": static_payload.get("component"),
                "inspector": static_panel,
                "microbenchmark": static_micro,
                "screenshot": note_shot("source_static_page_app"),
            }
            if static_payload.get("source") or static_payload.get("fiber_source"):
                report["problems"].append("the non-React page reported source metadata")
            if static_panel.get("status") != "unavailable":
                report["problems"].append(
                    f"non-React page status is {static_panel.get('status')!r}, expected 'unavailable'"
                )

            # ---- tab switch: the inspector must be empty on the new tab ----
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
                """
                (() => {
                  const panel = document.querySelector('%s');
                  if (!panel) return null;
                  const status = panel.querySelector('[data-testid="source-status"]');
                  return { text: panel.innerText, source_status: status ? status.textContent : null };
                })()
                """
                % PANEL
            )
            report["tab_switch"] = {
                "new_tab_clicked": bool(new_tab),
                "inspector": empty_after_tab,
                "empty": bool(empty_after_tab and "Click an element" in empty_after_tab.get("text", "")),
                "screenshot": note_shot("source_new_tab_app"),
            }
            if not report["tab_switch"]["empty"]:
                report["problems"].append("the new tab did not clear the inspector")

        return report
    finally:
        if httpd is not None:
            httpd.shutdown()
        report["complete"] = not report["problems"]
        (out_dir / "source_mapping_report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps({"complete": report["complete"], "problems": report["problems"]}, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--url", default="http://127.0.0.1:5199/")
    parser.add_argument("--out", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args()
    report = asyncio.run(run(args.debug_port, args.url, args.out.resolve()))
    return 0 if report.get("complete") else 1


if __name__ == "__main__":
    raise SystemExit(main())
