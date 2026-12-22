"""Real-browser responsive and interaction evidence for the refined pages.

For each page this probe:

* opens the page at 390, 430, 480, 640 and 768 CSS px, plus mobile landscape
  (844x390), reads the live viewport back and captures a real PNG;
* measures horizontal overflow and names the widest offending element;
* finds the navigation toggle from the DOM, clicks it, records whether the
  drawer actually changed state, captures the open state, then closes it again;
* presses Tab and records the focus order, then sweeps every focusable element
  and records whether it shows a visible focus indicator;
* lists every link target and classifies it (placeholder, in-page, external,
  missing).

A screenshot alone is never taken as proof that the drawer works: the verdict
comes from comparing `aria-expanded`, computed visibility and the panel rect
before and after the click.

Usage:
    python benchmarks/ui_quality/responsive_probe.py \
        --case dev_portfolio --pass refined \
        --html benchmarks/ui_quality/cases/dev_portfolio/refined.html
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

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
    is_frozen,
    sha256_file,
    write_json_atomic,
)
from agent.harness.visual_capture import verify_screenshot_file  # noqa: E402

EVIDENCE_ROOT = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase31"
LOCK_ROOT = ROOT / "benchmarks" / "ui_quality" / ".locks"

WIDTHS: tuple[tuple[int, int], ...] = ((390, 844), (430, 932), (480, 932), (640, 1024), (768, 1024))
LANDSCAPE: tuple[int, int] = (844, 390)

# -- browser-side scripts --------------------------------------------------

SCRIPT_OVERFLOW = r"""
return (() => {
  const vw = window.innerWidth;
  const out = [];
  const nodes = document.querySelectorAll('body *');
  let worst = 0;
  for (const el of nodes) {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const s = window.getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') continue;
    const over = Math.min(r.right - vw, -r.left);
    if (over > 1) {
      out.push({
        tag: el.tagName.toLowerCase(),
        cls: (el.className || '').toString().slice(0, 60),
        right: Math.round(r.right),
        left: Math.round(r.left),
        overflow_px: Math.round(over)
      });
      if (over > worst) worst = over;
    }
  }
  out.sort((a, b) => b.overflow_px - a.overflow_px);
  const de = document.documentElement;
  return {
    inner_width: vw,
    inner_height: window.innerHeight,
    scroll_width: Math.max(de.scrollWidth, document.body ? document.body.scrollWidth : 0),
    overflows: out.slice(0, 10),
    overflow_count: out.length,
    worst_overflow_px: Math.round(worst)
  };
})();
"""

SCRIPT_MARK_INTERACTIVE = r"""
return (() => {
  const vis = (el) => {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && r.width > 4 && r.height > 4;
  };
  document.querySelectorAll('[data-kryth-probe]').forEach((el) => el.removeAttribute('data-kryth-probe'));
  const toggles = [];
  const candidates = document.querySelectorAll('[aria-expanded], [class*="toggle" i], [class*="hamburger" i], button[aria-label*="menu" i]');
  for (const el of candidates) {
    if (!vis(el)) continue;
    const id = 'toggle-' + toggles.length;
    el.setAttribute('data-kryth-probe', id);
    const r = el.getBoundingClientRect();
    toggles.push({
      probe_id: id,
      tag: el.tagName.toLowerCase(),
      cls: (el.className || '').toString().slice(0, 60),
      text: (el.textContent || '').trim().slice(0, 40),
      aria_expanded: el.getAttribute('aria-expanded'),
      aria_controls: el.getAttribute('aria-controls'),
      rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) }
    });
  }
  const panels = [];
  const panelNodes = document.querySelectorAll('nav, [class*="drawer" i], [class*="offcanvas" i], [class*="nav-menu" i], [class*="sidebar" i], [id*="menu" i], [id*="drawer" i]');
  for (const el of panelNodes) {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const interactive = s.position === 'fixed' || s.position === 'absolute' || (s.transform && s.transform !== 'none');
    if (!interactive) continue;
    panels.push({
      tag: el.tagName.toLowerCase(),
      id: el.id || '',
      cls: (el.className || '').toString().slice(0, 60),
      display: s.display,
      visibility: s.visibility,
      opacity: s.opacity,
      transform: s.transform,
      position: s.position,
      visible: vis(el),
      onscreen: r.width > 4 && r.height > 4 && r.right > 1 && r.left < window.innerWidth - 1
        && r.bottom > 1 && r.top < window.innerHeight - 1,
      rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) }
    });
  }
  panels.sort((a, b) => (b.onscreen ? 1 : 0) - (a.onscreen ? 1 : 0));
  return { toggles, panels };
})();
"""

SCRIPT_READ_PANEL_STATE = r"""
return (() => {
  const vis = (el) => {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && r.width > 4 && r.height > 4;
  };
  const toggle = document.querySelector('[data-kryth-probe="toggle-0"]');
  // Displayed is not the same as on screen: an off-canvas panel keeps its box
  // but sits outside the viewport, which a screenshot shows as "nothing".
  const onScreen = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 4 && r.height > 4 && r.right > 1 && r.left < window.innerWidth - 1
      && r.bottom > 1 && r.top < window.innerHeight - 1;
  };
  const panels = [];
  for (const el of document.querySelectorAll('nav, [class*="drawer" i], [class*="offcanvas" i], [class*="nav-menu" i], [class*="sidebar" i], [id*="menu" i], [id*="drawer" i]')) {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (!(s.position === 'fixed' || s.position === 'absolute' || (s.transform && s.transform !== 'none'))) continue;
    panels.push({
      cls: (el.className || '').toString().slice(0, 60),
      display: s.display,
      opacity: s.opacity,
      transform: s.transform,
      visible: vis(el),
      onscreen: onScreen(el),
      rect: { x: Math.round(r.x), width: Math.round(r.width), right: Math.round(r.right) }
    });
  }
  panels.sort((a, b) => (b.onscreen ? 1 : 0) - (a.onscreen ? 1 : 0));
  return {
    aria_expanded: toggle ? toggle.getAttribute('aria-expanded') : null,
    body_scroll_locked: ['hidden', 'clip'].includes(window.getComputedStyle(document.body).overflowY),
    panel: panels[0] || null,
    panel_count: panels.length
  };
})();
"""

SCRIPT_FOCUS_ORDER = r"""
return (() => {
  const vis = (el) => {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && r.width > 0 && r.height > 0;
  };
  const focusables = [...document.querySelectorAll('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])')]
    .filter((el) => vis(el) && !el.disabled);
  const order = [];
  for (const el of focusables) {
    // `focusVisible: true` asks Chromium to apply :focus-visible, which is the
    // state a keyboard user actually gets. If the browser ignores the option,
    // the element is reported as unknown instead of "no indicator".
    try { el.focus({ focusVisible: true }); } catch (err) { el.focus(); }
    const accepted = document.activeElement === el;
    const focusVisible = el.matches(':focus-visible');
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const outlineWidth = parseFloat(s.outlineWidth) || 0;
    const hasOutline = s.outlineStyle !== 'none' && outlineWidth > 0;
    const hasShadow = Boolean(s.boxShadow && s.boxShadow !== 'none');
    order.push({
      index: order.length,
      tag: el.tagName.toLowerCase(),
      label: (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40),
      focus_accepted: accepted,
      focus_visible_matched: focusVisible,
      in_viewport: r.top < window.innerHeight && r.bottom > 0 && r.left < window.innerWidth && r.right > 0,
      outlined: hasOutline,
      shadowed: hasShadow,
      focus_indicator: hasOutline || hasShadow,
      outline: hasOutline ? `${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}` : 'none'
    });
  }
  const refused = order.filter((item) => !item.focus_accepted);
  const known = order.filter((item) => item.focus_visible_matched);
  const missing = known.filter((item) => !item.focus_indicator);
  return {
    method: 'sequential element.focus({focusVisible:true}) in DOM order',
    focusable_count: order.length,
    focus_accepted: order.length - refused.length,
    refused_focus: refused.length,
    focus_visible_state_known: known.length,
    with_indicator: known.length - missing.length,
    without_indicator: missing.length,
    indicator_unknown: order.length - known.length,
    order: order.slice(0, 40),
    missing_examples: missing.slice(0, 8)
  };
})();
"""

SCRIPT_FOCUS_CSS = r"""
return (() => {
  const rules = [];
  for (const sheet of document.styleSheets) {
    let list = [];
    try { list = sheet.cssRules || []; } catch (err) { continue; }
    const walk = (items) => {
      for (const rule of items) {
        if (rule.cssRules) { walk(rule.cssRules); continue; }
        const selector = rule.selectorText || '';
        if (!selector.includes(':focus')) continue;
        rules.push({
          selector: selector.slice(0, 120),
          outline: rule.style.outline || '',
          outline_width: rule.style.outlineWidth || '',
          box_shadow: rule.style.boxShadow || '',
          background: rule.style.backgroundColor || ''
        });
      }
    };
    walk(list);
  }
  return { rules: rules.slice(0, 20), count: rules.length };
})();
"""

SCRIPT_FOCUS_FIRST = r"""
return (() => {
  const el = document.querySelector('a[href], button, input, [tabindex]:not([tabindex="-1"])');
  if (!el) return { focused: false };
  el.focus();
  const s = window.getComputedStyle(el);
  return {
    focused: document.activeElement === el,
    tag: el.tagName.toLowerCase(),
    label: (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40),
    outline: `${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}`,
    box_shadow: s.boxShadow || 'none'
  };
})();
"""

SCRIPT_CLEAR_FOCUS = r"""
return (() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); return { cleared: true }; })();
"""

SCRIPT_LINKS = r"""
return (() => {
  const vis = (el) => {
    const s = window.getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && r.width > 0 && r.height > 0;
  };
  const ids = [...document.querySelectorAll('[id]')].map((el) => el.id);
  return {
    ids,
    links: [...document.querySelectorAll('a')].map((el) => ({
      text: (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 50),
      href_attr: el.getAttribute('href'),
      resolved: el.href,
      visible: vis(el),
      aria_label: el.getAttribute('aria-label') || ''
    }))
  };
})();
"""

CLICK_TOGGLE = r"""
return (() => {
  const el = document.querySelector('[data-kryth-probe="toggle-0"]');
  if (!el) return { clicked: false, reason: 'toggle not found' };
  el.click();
  return { clicked: true };
})();
"""

SCRIPT_ACTIVE_ELEMENT = r"""
return (() => {
  const el = document.activeElement;
  if (!el || el === document.body) return { body: true };
  const s = window.getComputedStyle(el);
  const r = el.getBoundingClientRect();
  const outlineWidth = parseFloat(s.outlineWidth) || 0;
  return {
    tag: el.tagName.toLowerCase(),
    label: (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40),
    outline: s.outlineStyle !== 'none' && outlineWidth > 0 ? `${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}` : 'none',
    shadow: s.boxShadow || 'none',
    in_viewport: r.top < window.innerHeight && r.bottom > 0 && r.left < window.innerWidth && r.right > 0
  };
})();
"""


def classify_cta(
    href_attr: str | None,
    resolved: str,
    element_ids: set[str],
    page_dir: Path,
    page_name: str,
) -> dict[str, str]:
    """Classify one link destination. Never claim an offline URL is valid."""
    attr = (href_attr or "").strip()
    if not attr:
        return {"status": "placeholder", "detail": "link has no href"}
    low = attr.lower()
    if low in {"#", "#!", "javascript:void(0)", "javascript:;", "about:blank"}:
        return {"status": "placeholder", "detail": f"href is {attr!r}, which goes nowhere"}
    if low.startswith("javascript:"):
        return {"status": "invalid", "detail": "javascript: URL instead of a destination"}
    if attr.startswith("#"):
        target = attr[1:]
        if target and target in element_ids:
            return {"status": "in-page-ok", "detail": f"#{target} exists on the page"}
        return {"status": "invalid", "detail": f"#{target} has no matching id"}
    attr_scheme = urlparse(attr).scheme.lower()
    if not attr_scheme:
        # A relative or root-relative path is served from the capture directory.
        name = Path(urlparse(attr).path or "").name
        if name and (page_dir / name).is_file():
            return {"status": "local-file-ok", "detail": f"{name} exists in the capture directory"}
        return {"status": "missing-file", "detail": f"relative target {attr!r} does not exist next to the page"}

    parsed = urlparse(resolved or "")
    scheme = parsed.scheme.lower()
    if scheme in {"mailto", "tel"}:
        return {"status": "contact-scheme", "detail": f"{scheme}: link"}
    if scheme in {"http", "https"}:
        if parsed.hostname in {"127.0.0.1", "localhost"} and page_name in (parsed.path or ""):
            return {"status": "in-page-ok", "detail": "same served page"}
        if parsed.hostname in {"127.0.0.1", "localhost"}:
            return {"status": "local-unverified", "detail": "local URL not part of this capture"}
        return {
            "status": "external-unverified",
            "detail": "external URL; reachability was not tested in this offline probe",
        }
    return {"status": "invalid", "detail": f"unsupported URL scheme {scheme!r}"}


# -- driver ----------------------------------------------------------------


class Probe:
    def __init__(
        self, cdp: Any, page_file: Path, page_url: str, out_dir: Path, case: str, pass_name: str
    ) -> None:
        self.cdp = cdp
        self.page_file = page_file
        self.page_url = page_url
        self.out_dir = out_dir
        self.case = case
        self.pass_name = pass_name
        self.problems: list[str] = []

    async def invoke(self, command: str, args: dict[str, Any]) -> Any:
        return await self.cdp.evaluate(build_invoke_js(command, args))

    async def open_at(
        self, tab_id: str, width: int, height: int, request_width: int, request_height: int
    ) -> dict[str, Any]:
        await self.invoke(
            "browser_open",
            {
                "tabId": tab_id,
                "url": self.page_url,
                "x": 0,
                "y": 0,
                "width": request_width,
                "height": request_height,
                "incognito": False,
            },
        )
        state: dict[str, Any] = {}
        deadline = asyncio.get_running_loop().time() + 25
        while asyncio.get_running_loop().time() < deadline:
            state = await self.invoke("browser_action", {"action": "read_state", "params": {}})
            if isinstance(state, dict) and state.get("ok") and state.get("ready_state") == "complete":
                break
            await asyncio.sleep(0.5)
        return state if isinstance(state, dict) else {}

    async def eval(self, script: str) -> Any:
        result = await self.invoke("browser_action", {"action": "evaluate", "params": {"script": script}})
        text = (result or {}).get("text") if isinstance(result, dict) else None
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"_unparsed": text[:400]}

    async def screenshot(self, name: str, width: int, height: int) -> dict[str, Any]:
        capture = await self.invoke(
            "browser_action",
            {
                "action": "capture_screenshot",
                "params": {"expected_width": width, "expected_height": height},
            },
        )
        if not isinstance(capture, dict) or not capture.get("screenshot_path"):
            self.problems.append(f"{name}: no screenshot_path returned")
            return {"ok": False, "problems": ["no screenshot_path returned"]}
        target = self.out_dir / f"{name}.png"
        shutil.copyfile(capture["screenshot_path"], target)
        dpr = float(capture.get("device_pixel_ratio") or 1.0)
        verification = verify_screenshot_file(
            target, expected_width=width, expected_height=height, device_pixel_ratio=dpr, tolerance_px=1
        )
        payload = {
            **verification.to_dict(),
            "device_pixel_ratio": dpr,
            "live_viewport": {
                "width": capture.get("viewport_width"),
                "height": capture.get("viewport_height"),
            },
        }
        if not verification.ok:
            self.problems.append(f"{name}: {(verification.problems or ['capture not ok'])[0]}")
        return payload

    async def bridge_tab_probe(self) -> dict[str, Any]:
        """Ask the app's own keyboard action to press Tab and record what moved.

        The app page and the child browser webview are separate WebView2
        controls, so CDP `Input.dispatchKeyEvent` cannot target the page under
        test. The bridge's `press_key` action is the only keyboard path the
        benchmark can use; this records whether it actually moves focus.
        """
        await self.eval(SCRIPT_FOCUS_FIRST)
        start = await self.eval(SCRIPT_ACTIVE_ELEMENT)
        presses: list[dict[str, Any]] = []
        for _ in range(3):
            await self.invoke("browser_action", {"action": "press_key", "params": {"key": "Tab"}})
            await asyncio.sleep(0.1)
            presses.append(await self.eval(SCRIPT_ACTIVE_ELEMENT))
        labels = [item.get("label") for item in presses if isinstance(item, dict)]
        start_label = (start or {}).get("label")
        return {
            "method": "browser_action press_key(Tab)",
            "start": start,
            "after": presses,
            "focus_moved": any(label and label != start_label for label in labels),
            "note": (
                "press_key dispatches a synthetic KeyboardEvent, which does not run "
                "the browser's Tab focus navigation"
            ),
        }

    async def probe_viewport(self, width: int, height: int, landscape: bool = False) -> dict[str, Any]:
        label = f"{width}x{height}" + ("-landscape" if landscape else "")
        # At DPR 1.25 the pane rounds a fractional size up by 1 CSS px.
        request_width = width if width >= 768 else width - 1
        request_height = height - 1 if landscape else height
        tab_id = f"probe-{self.case}-{width}-{height}"[:40]
        result: dict[str, Any] = {
            "label": label,
            "requested_css_viewport": {"width": width, "height": height},
            "requested_pane_width": request_width,
            "requested_pane_height": request_height,
        }
        state = await self.open_at(tab_id, width, height, request_width, request_height)
        live_w = state.get("viewport_width")
        live_h = state.get("viewport_height")
        result["live_viewport"] = {"width": live_w, "height": live_h}
        if live_w != width or live_h != height:
            result["viewport_ok"] = False
            result["viewport_problem"] = f"requested {width}x{height}, live {live_w}x{live_h}"
            self.problems.append(f"{label}: viewport mismatch ({live_w}x{live_h})")
            return result
        result["viewport_ok"] = True

        result["overflow"] = await self.eval(SCRIPT_OVERFLOW)
        result["closed_screenshot"] = await self.screenshot(f"{self.case}_{self.pass_name}_{label}_closed", width, height)

        # Drawer: measure, click, measure, capture, close.
        interactive = await self.eval(SCRIPT_MARK_INTERACTIVE)
        result["toggle_count"] = len((interactive or {}).get("toggles") or [])
        drawer: dict[str, Any] = {
            "toggles": (interactive or {}).get("toggles") or [],
            "panels": (interactive or {}).get("panels") or [],
        }
        if drawer["toggles"]:
            before = await self.eval(SCRIPT_READ_PANEL_STATE)
            # Click through the bridge, so the script runs inside the captured
            # page (the CDP session is the app shell, not the child webview).
            click = await self.eval(CLICK_TOGGLE)
            await asyncio.sleep(0.45)
            after_open = await self.eval(SCRIPT_READ_PANEL_STATE)
            drawer["click_returned"] = click
            drawer["state_before"] = before
            drawer["state_open"] = after_open
            drawer["open_screenshot"] = await self.screenshot(
                f"{self.case}_{self.pass_name}_{label}_drawer-open", width, height
            )
            before_state = before or {}
            open_state = after_open or {}
            before_panel = before_state.get("panel") or {}
            open_panel = open_state.get("panel") or {}
            aria_flipped = before_state.get("aria_expanded") != open_state.get("aria_expanded")
            onscreen_after = bool(open_panel.get("onscreen"))
            before_x = int((before_panel.get("rect") or {}).get("x") or 0)
            open_x = int((open_panel.get("rect") or {}).get("x") or 0)
            moved = abs(open_x - before_x) > 8
            closed_shot = result.get("closed_screenshot") or {}
            open_shot = drawer.get("open_screenshot") or {}
            drawer["aria_flipped"] = aria_flipped
            drawer["panel_onscreen_after_open"] = onscreen_after
            drawer["panel_x_before"] = before_x
            drawer["panel_x_after"] = open_x
            drawer["open_screenshot_differs"] = bool(
                closed_shot.get("sha256") and open_shot.get("sha256")
                and closed_shot.get("sha256") != open_shot.get("sha256")
            )
            # Close again so later evidence is the default state.
            await self.eval(CLICK_TOGGLE)
            await asyncio.sleep(0.45)
            closed_state = await self.eval(SCRIPT_READ_PANEL_STATE)
            drawer["state_closed_after"] = closed_state
            closed_panel = (closed_state or {}).get("panel") or {}
            closed_ok = not bool(closed_panel.get("onscreen"))
            drawer["closed_after_second_click"] = closed_ok
            if onscreen_after and (aria_flipped or moved):
                drawer["verdict"] = "functional" if closed_ok else "stuck-open"
            elif aria_flipped or moved:
                # The state changed but the panel never entered the viewport:
                # an accessible name change with nothing for the user to see.
                drawer["verdict"] = "not-visible"
                self.problems.append(
                    f"{label}: drawer state changed but the panel stayed off-screen"
                )
            else:
                drawer["verdict"] = "not-functional"
                self.problems.append(f"{label}: drawer toggle did not change drawer state")
            if drawer["verdict"] == "stuck-open":
                self.problems.append(f"{label}: drawer did not return to the closed state")
        else:
            drawer["verdict"] = "no-toggle"
        result["drawer"] = drawer

        # Keyboard: real Tab through the app action, then a focus sweep that
        # records order and the visible focus indicator of every focusable.
        result["bridge_tab"] = await self.bridge_tab_probe()
        await self.eval(SCRIPT_CLEAR_FOCUS)
        result["focus_css"] = await self.eval(SCRIPT_FOCUS_CSS)
        result["focus_visibility"] = await self.eval(SCRIPT_FOCUS_ORDER)
        result["focus_first"] = await self.eval(SCRIPT_FOCUS_FIRST)
        result["focus_screenshot"] = await self.screenshot(
            f"{self.case}_{self.pass_name}_{label}_focus", width, height
        )
        await self.eval(SCRIPT_CLEAR_FOCUS)
        result["links"] = await self._links(label)
        return result

    async def _links(self, label: str) -> dict[str, Any]:
        data = await self.eval(SCRIPT_LINKS)
        if not isinstance(data, dict):
            return {"error": "link script returned no payload"}
        ids = set(data.get("ids") or [])
        page_dir = self.page_file.parent
        classified = []
        for link in data.get("links") or []:
            verdict = classify_cta(
                link.get("href_attr"), link.get("resolved") or "", ids, page_dir, self.page_file.name
            )
            classified.append({**link, **verdict})
        invalid = [item for item in classified if item["status"] in {"placeholder", "invalid", "missing-file"}]
        if invalid:
            self.problems.append(f"{label}: {len(invalid)} link(s) have no valid destination")
        return {
            "total": len(classified),
            "invalid_count": len(invalid),
            "by_status": {status: sum(1 for item in classified if item["status"] == status) for status in sorted({item["status"] for item in classified})},
            "invalid": invalid[:10],
            "all": classified,
        }


async def run(case: str, pass_name: str, page_file: Path, out_dir: Path, debug_port: int) -> dict[str, Any]:
    from websockets.asyncio.client import connect

    target = wait_for_target(debug_port)
    ws_url = target.get("webSocketDebuggerUrl")
    if not ws_url:
        raise RuntimeError("WebView2 target has no webSocketDebuggerUrl.")
    httpd, base_url = serve(page_file.parent)
    page_url = f"{base_url}/{page_file.name}"
    report: dict[str, Any] = {
        "case": case,
        "pass": pass_name,
        "html": str(page_file),
        "html_sha256": sha256_file(page_file),
        "page_url": page_url,
        "viewports": {},
        "problems": [],
    }
    try:
        async with connect(ws_url, max_size=None, open_timeout=20) as ws:
            from benchmarks.ui_quality.live_desktop_capture import Cdp

            cdp = Cdp(ws, target["id"])
            await cdp.send("Runtime.enable")
            probe = Probe(cdp, page_file, page_url, out_dir, case, pass_name)
            for width, height in WIDTHS:
                report["viewports"][f"{width}x{height}"] = await probe.probe_viewport(width, height)
            report["viewports"]["844x390-landscape"] = await probe.probe_viewport(*LANDSCAPE, landscape=True)
            report["problems"] = probe.problems
            for tab_width, tab_height in (*WIDTHS, LANDSCAPE):
                try:
                    await probe.invoke(
                        "browser_close_tab", {"tabId": f"probe-{case}-{tab_width}-{tab_height}"[:40]}
                    )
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
    parser.add_argument("--pass", dest="pass_name", default="refined")
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--debug-port", type=int, default=9333)
    args = parser.parse_args()

    page_file = args.html.resolve()
    if not page_file.is_file():
        print(f"HTML file does not exist: {page_file}", file=sys.stderr)
        return 2
    if args.out_dir is not None:
        out_dir = args.out_dir.resolve()
        if is_frozen(out_dir):
            print(f"Refusing to write into frozen evidence: {out_dir}", file=sys.stderr)
            return 2
        out_dir.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = allocate_run_dir(EVIDENCE_ROOT / "responsive", args.case, args.pass_name)
    assert_not_frozen(out_dir)

    try:
        with CaseLock(LOCK_ROOT, args.case, f"responsive-{args.pass_name}"):
            report = asyncio.run(
                run(args.case, args.pass_name, page_file, out_dir, args.debug_port)
            )
    except ArtifactError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    report["html_sha256_after"] = sha256_file(page_file)
    report["html_unchanged"] = report["html_sha256_after"] == report["html_sha256"]
    if not report["html_unchanged"]:
        report["problems"].append("html-changed: the page changed during the probe")
    report["run_dir"] = str(out_dir)
    write_json_atomic(out_dir / f"{args.case}_{args.pass_name}_probe.json", report)
    summary = {
        label: {
            "viewport_ok": data.get("viewport_ok"),
            "scroll_width": (data.get("overflow") or {}).get("scroll_width"),
            "inner_width": (data.get("overflow") or {}).get("inner_width"),
            "overflow_count": (data.get("overflow") or {}).get("overflow_count"),
            "drawer": (data.get("drawer") or {}).get("verdict"),
            "focusables": (data.get("focus_visibility") or {}).get("focusable_count"),
            "tab_key_moved_focus": (data.get("bridge_tab") or {}).get("focus_moved"),
            "focus_without_indicator": (data.get("focus_visibility") or {}).get("without_indicator"),
            "invalid_links": (data.get("links") or {}).get("invalid_count"),
            "screenshots": {
                "closed": (data.get("closed_screenshot") or {}).get("ok"),
                "drawer_open": ((data.get("drawer") or {}).get("open_screenshot") or {}).get("ok"),
                "focus": (data.get("focus_screenshot") or {}).get("ok"),
            },
        }
        for label, data in report["viewports"].items()
    }
    print(json.dumps({"case": args.case, "summary": summary, "problems": report["problems"]}, indent=2))
    print(f"\nrun dir: {out_dir}")
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
