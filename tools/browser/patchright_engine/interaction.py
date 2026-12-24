"""DOM inspection and interaction helpers backed by Patchright."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode

_SNAPSHOT_SCRIPT = """
() => {
  const sel = 'a,button,input,textarea,select,[role="button"],[role="link"],[role="textbox"],[contenteditable="true"]';
  const nodes = Array.from(document.querySelectorAll(sel)).filter((el) => {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const style = window.getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') return false;
    if (style.pointerEvents === 'none') return false;
    if (el.getAttribute('aria-hidden') === 'true') return false;
    if (el.type === 'hidden') return false;
    return true;
  }).slice(0, 200);
  return nodes.map((el, i) => {
    const ref = '@e' + (i + 1);
    el.setAttribute('data-kryth-ref', ref);
    const label = (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('placeholder') || '').trim().slice(0, 120);
    return {
      ref,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute('role') || '',
      text: label,
      name: el.getAttribute('name') || '',
      type: el.getAttribute('type') || '',
      id: el.id || '',
    };
  });
}
"""


def _resolve_selector(selector: str | None, ref: str | None) -> str:
    if selector:
        return selector
    if ref:
        return f'[data-kryth-ref="{ref}"]'
    raise BrowserError(
        BrowserErrorCode.SELECTOR_NOT_FOUND,
        "A CSS selector or @eN ref is required.",
        operation="interaction.selector",
        recoverable=False,
    )


# JavaScript that reports whether an element is truly visible and interactable
# in the current viewport.  Playwright's built-in actionability catches the most
# common cases (display:none, visibility:hidden, zero-size boxes) but not every
# collapsed/responsive state — e.g. YouTube's narrow header collapses its search
# <input> behind a magnifying-glass icon while the input still reports a rect.
# We run our own check so fill/click fail loudly instead of silently succeeding
# on a hidden element.
_VISIBLE_CHECK_SCRIPT = """
(el) => {
  if (!el) return { visible: false, reason: 'not_found' };
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) {
    return { visible: false, reason: 'zero_size', width: rect.width, height: rect.height };
  }
  const style = window.getComputedStyle(el);
  if (style.display === 'none') return { visible: false, reason: 'display_none' };
  if (style.visibility === 'hidden' || style.visibility === 'collapse') {
    return { visible: false, reason: 'visibility_hidden' };
  }
  // offsetParent is null for display:none and for some collapsed containers,
  // but position:fixed elements legitimately have no offset parent.
  if (el.offsetParent === null && style.position !== 'fixed') {
    return { visible: false, reason: 'collapsed_container' };
  }
  if (el.getAttribute('aria-hidden') === 'true') return { visible: false, reason: 'aria_hidden' };
  if (el.type === 'hidden') return { visible: false, reason: 'type_hidden' };
  return { visible: true, width: rect.width, height: rect.height };
}
"""


async def _assert_visible(page: Any, target: str, operation: str) -> None:
    """Raise a clear error when the target element is not visible/interactable."""
    try:
        info = await page.locator(target).first.evaluate(_VISIBLE_CHECK_SCRIPT)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.SELECTOR_NOT_FOUND,
            f"Could not inspect element '{target}' for visibility: {exc}",
            operation=operation,
            recoverable=True,
        ) from exc
    if not isinstance(info, dict) or not info.get("visible"):
        reason = info.get("reason", "unknown") if isinstance(info, dict) else "unknown"
        extra = ""
        if isinstance(info, dict):
            parts = []
            for key in ("width", "height"):
                if info.get(key) is not None:
                    parts.append(f"{key}={info[key]}")
            if parts:
                extra = " (" + ", ".join(parts) + ")"
        raise BrowserError(
            BrowserErrorCode.ELEMENT_NOT_VISIBLE,
            (
                f"Element '{target}' is hidden or collapsed in the current viewport "
                f"(reason: {reason}{extra}). Click the toggle/search icon first or "
                f"scroll it into view before filling or clicking."
            ),
            operation=operation,
            recoverable=True,
        )


async def snapshot(page: Any) -> dict[str, Any]:
    try:
        elements = await page.evaluate(_SNAPSHOT_SCRIPT)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"DOM snapshot failed: {exc}",
            operation="dom.snapshot",
            recoverable=True,
        ) from exc
    lines = []
    for element in elements:
        label = element.get("text") or ""
        lines.append(f"{element['ref']} {element['tag']} \"{label}\"")
    try:
        title = await page.title()
    except Exception:
        title = ""
    return {"elements": elements, "lines": lines, "count": len(elements), "url": page.url, "title": title}


async def click(
    page: Any,
    *,
    selector: str | None = None,
    ref: str | None = None,
    timeout_ms: int = 15_000,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    if x is not None and y is not None:
        try:
            await page.mouse.click(float(x), float(y))
        except Exception as exc:
            raise BrowserError(
                BrowserErrorCode.ACTION_FAILED,
                f"Coordinate click failed: {exc}",
                operation="interaction.click",
                recoverable=True,
            ) from exc
        return {"clicked": True, "x": float(x), "y": float(y), "url": page.url}
    target = _resolve_selector(selector, ref)
    await _assert_visible(page, target, "interaction.click")
    try:
        await page.locator(target).first.click(timeout=timeout_ms)
    except Exception as exc:
        code = BrowserErrorCode.ACTION_TIMEOUT if "timeout" in type(exc).__name__.lower() else BrowserErrorCode.ACTION_FAILED
        raise BrowserError(code, f"Click on '{target}' failed: {exc}", operation="interaction.click", recoverable=True) from exc
    return {"clicked": True, "selector": target, "url": page.url}


async def type_text(
    page: Any,
    *,
    text: str,
    selector: str | None = None,
    ref: str | None = None,
    clear: bool = True,
    timeout_ms: int = 15_000,
) -> dict[str, Any]:
    target = _resolve_selector(selector, ref)
    await _assert_visible(page, target, "interaction.type")
    try:
        locator = page.locator(target).first
        if clear:
            await locator.fill("", timeout=timeout_ms)
        await locator.type(str(text), timeout=timeout_ms)
    except Exception as exc:
        code = BrowserErrorCode.ACTION_TIMEOUT if "timeout" in type(exc).__name__.lower() else BrowserErrorCode.ACTION_FAILED
        raise BrowserError(code, f"Typing into '{target}' failed: {exc}", operation="interaction.type", recoverable=True) from exc
    return {"typed": True, "selector": target, "length": len(str(text))}


async def press(page: Any, *, key: str, selector: str | None = None, ref: str | None = None) -> dict[str, Any]:
    try:
        if selector or ref:
            await page.locator(_resolve_selector(selector, ref)).first.press(key)
        else:
            await page.keyboard.press(key)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"Key press '{key}' failed: {exc}",
            operation="interaction.press",
            recoverable=True,
        ) from exc
    return {"pressed": key}


async def scroll(page: Any, *, delta_x: int = 0, delta_y: int = 600) -> dict[str, Any]:
    try:
        await page.mouse.wheel(int(delta_x), int(delta_y))
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"Scroll failed: {exc}",
            operation="interaction.scroll",
            recoverable=True,
        ) from exc
    # Wheel input is applied asynchronously by the compositor; give it a
    # moment before reading the scroll offset so the reported position is real.
    await asyncio.sleep(0.08)
    try:
        position = await page.evaluate("() => ({ x: window.scrollX, y: window.scrollY })")
    except Exception:
        position = {"x": 0, "y": 0}
    return {"scrolled": True, "position": position}


async def evaluate(page: Any, *, script: str) -> dict[str, Any]:
    if not script or not script.strip():
        raise BrowserError(
            BrowserErrorCode.ACTION_NOT_ALLOWED,
            "An evaluation script is required.",
            operation="interaction.evaluate",
            recoverable=False,
        )
    expr = script.strip()
    # The tool's computed-styles scripts are function bodies (`return (...)()`),
    # which Playwright only accepts wrapped in an arrow function.
    if expr.startswith("return ") or expr.startswith("return("):
        expr = "() => { " + expr + " }"
    try:
        value = await page.evaluate(expr)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"Script evaluation failed: {exc}",
            operation="interaction.evaluate",
            recoverable=True,
        ) from exc
    return {"value": value}


async def page_info(page: Any) -> dict[str, Any]:
    url = ""
    title = ""
    ready_state = ""
    try:
        url = str(getattr(page, "url", "") or "")
    except Exception:
        url = ""
    try:
        title = str(await page.title())
    except Exception:
        title = ""
    try:
        ready_state = str(await page.evaluate("() => document.readyState"))
    except Exception:
        ready_state = ""
    return {"url": url, "title": title, "ready_state": ready_state}


async def read_page(page: Any, *, max_chars: int = 40_000) -> dict[str, Any]:
    try:
        text = await page.evaluate(
            "() => (document.body ? document.body.innerText : '') || ''"
        )
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"Could not read page text: {exc}",
            operation="interaction.read_page",
            recoverable=True,
        ) from exc
    info = await page_info(page)
    return {**info, "text": str(text or "")[:max_chars]}


async def page_state_snapshot(page: Any) -> dict[str, Any]:
    info = await page_info(page)
    detail: dict[str, Any] = {}
    try:
        detail = await page.evaluate(
            """() => ({
                scroll: { x: Math.round(window.scrollX), y: Math.round(window.scrollY) },
                viewport: {
                    width: window.innerWidth, height: window.innerHeight,
                    dpr: window.devicePixelRatio || 1,
                    scroll_width: document.documentElement.scrollWidth,
                    scroll_height: document.documentElement.scrollHeight,
                },
            })"""
        )
    except Exception:
        detail = {}
    return {**info, **(detail if isinstance(detail, dict) else {})}


async def select_option(
    page: Any,
    *,
    selector: str | None = None,
    ref: str | None = None,
    value: Any = None,
    timeout_ms: int = 15_000,
) -> dict[str, Any]:
    target = _resolve_selector(selector, ref)
    if value is None:
        raise BrowserError(
            BrowserErrorCode.ACTION_NOT_ALLOWED,
            "'select_option' requires a non-empty 'value'.",
            operation="interaction.select_option",
            recoverable=False,
        )
    try:
        await page.locator(target).first.select_option(str(value), timeout=timeout_ms)
    except Exception as exc:
        code = BrowserErrorCode.ACTION_TIMEOUT if "timeout" in type(exc).__name__.lower() else BrowserErrorCode.ACTION_FAILED
        raise BrowserError(
            code,
            f"Selecting '{value}' in '{target}' failed: {exc}",
            operation="interaction.select_option",
            recoverable=True,
        ) from exc
    return {
        "selected": True,
        "selector": target,
        "value": str(value),
        "url": str(getattr(page, "url", "") or ""),
    }


async def wait(page: Any, *, ms: int = 1000) -> dict[str, Any]:
    duration = max(0, min(int(ms), 30_000))
    await asyncio.sleep(duration / 1000.0)
    return {"waited_ms": duration}


async def _check_conditions(
    page: Any,
    *,
    text: str | None,
    selector: str | None,
    url_contains: str | None,
) -> tuple[bool, dict[str, Any]]:
    found: dict[str, Any] = {}
    ok = True
    if url_contains:
        url = str(getattr(page, "url", "") or "")
        found["url"] = url
        if url_contains not in url:
            ok = False
    if selector:
        try:
            count = await page.locator(selector).count()
        except Exception:
            count = 0
        found["selector_count"] = count
        if count < 1:
            ok = False
    if text:
        try:
            body = await page.evaluate("() => (document.body ? document.body.innerText : '') || ''")
        except Exception:
            body = ""
        present = str(text) in str(body)
        found["text_present"] = present
        if not present:
            ok = False
    return ok, found


async def wait_for(
    page: Any,
    *,
    text: str | None = None,
    selector: str | None = None,
    url_contains: str | None = None,
    timeout_ms: int = 5000,
) -> dict[str, Any]:
    limit = max(100, min(int(timeout_ms), 30_000)) / 1000.0
    deadline = time.monotonic() + limit
    while True:
        ok, found = await _check_conditions(
            page, text=text, selector=selector, url_contains=url_contains
        )
        if ok:
            return {"matched": True, **found}
        if time.monotonic() >= deadline:
            raise BrowserError(
                BrowserErrorCode.ACTION_TIMEOUT,
                f"Timed out after {int(limit * 1000)}ms waiting for "
                f"text={text!r} selector={selector!r} url_contains={url_contains!r}.",
                operation="interaction.wait_for",
                recoverable=True,
            )
        await asyncio.sleep(0.1)


async def verify(
    page: Any,
    *,
    text: str | None = None,
    selector: str | None = None,
    url_contains: str | None = None,
) -> dict[str, Any]:
    ok, found = await _check_conditions(
        page, text=text, selector=selector, url_contains=url_contains
    )
    return {"verified": ok, **found, "url": str(getattr(page, "url", "") or "")}


def map_frame_point(
    x: float,
    y: float,
    *,
    frame_width: int,
    frame_height: int,
    viewport_width: int,
    viewport_height: int,
) -> tuple[float, float]:
    """Map a point on a scaled frame image to page viewport coordinates."""
    if frame_width <= 0 or frame_height <= 0:
        raise BrowserError(
            BrowserErrorCode.ACTION_NOT_ALLOWED,
            "Frame dimensions must be positive to map coordinates.",
            operation="interaction.map_frame_point",
            recoverable=False,
        )
    sx = viewport_width / frame_width
    sy = viewport_height / frame_height
    return (max(0.0, min(viewport_width, x * sx)), max(0.0, min(viewport_height, y * sy)))


_INSPECT_ELEMENT_SCRIPT = """
(el) => {
  if (!el) return null;
  const rect = el.getBoundingClientRect();
  const style = window.getComputedStyle(el);
  const attrs = {};
  for (const attr of Array.from(el.attributes || [])) {
    attrs[attr.name] = String(attr.value).slice(0, 500);
  }
  const classes = typeof el.className === 'string' ? el.className.trim().split(/\\s+/).filter(Boolean) : [];
  return {
    tag: el.tagName ? el.tagName.toLowerCase() : '',
    id: el.id || '',
    classes,
    text: String(el.innerText || el.textContent || '').trim().slice(0, 500),
    value: 'value' in el ? String(el.value || '').slice(0, 500) : '',
    html: String(el.outerHTML || '').slice(0, 2000),
    attributes: attrs,
    bounds: {
      x: Math.round(rect.x),
      y: Math.round(rect.y),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      top: Math.round(rect.top),
      left: Math.round(rect.left),
      bottom: Math.round(rect.bottom),
      right: Math.round(rect.right),
    },
    computed: {
      color: style.color,
      backgroundColor: style.backgroundColor,
      fontSize: style.fontSize,
      fontFamily: style.fontFamily,
      display: style.display,
      position: style.position,
    },
  };
}
"""

_CLEAR_HIGHLIGHT_SCRIPT = """
() => {
  for (const el of Array.from(document.querySelectorAll('[data-kryth-selected="true"]'))) {
    el.style.outline = '';
    el.style.outlineOffset = '';
    el.removeAttribute('data-kryth-selected');
  }
  return true;
}
"""

_INSPECT_POINT_SCRIPT = """
({ x, y }) => {
  const el = document.elementFromPoint(x, y);
  if (!el) return null;
  const rect = el.getBoundingClientRect();
  const style = window.getComputedStyle(el);
  const attrs = {};
  for (const attr of Array.from(el.attributes || [])) attrs[attr.name] = String(attr.value).slice(0, 500);
  const classes = typeof el.className === 'string' ? el.className.trim().split(/\\s+/).filter(Boolean) : [];
  return {
    tag: el.tagName ? el.tagName.toLowerCase() : '',
    id: el.id || '',
    classes,
    text: String(el.innerText || el.textContent || '').trim().slice(0, 500),
    value: 'value' in el ? String(el.value || '').slice(0, 500) : '',
    html: String(el.outerHTML || '').slice(0, 2000),
    attributes: attrs,
    bounds: {
      x: Math.round(rect.x), y: Math.round(rect.y),
      width: Math.round(rect.width), height: Math.round(rect.height),
      top: Math.round(rect.top), left: Math.round(rect.left),
      bottom: Math.round(rect.bottom), right: Math.round(rect.right),
    },
    computed: {
      color: style.color,
      backgroundColor: style.backgroundColor,
      fontSize: style.fontSize,
      fontFamily: style.fontFamily,
      display: style.display,
      position: style.position,
    },
  };
}
"""


async def inspect_page(page: Any) -> dict[str, Any]:
    from tools.browser.patchright_engine.navigation import page_state

    state = await page_state(page)
    try:
        metadata = await page.evaluate(
            """() => ({
              title: document.title || '',
              readyState: document.readyState || '',
              elementCount: document.querySelectorAll('*').length,
              headings: Array.from(document.querySelectorAll('h1,h2,h3')).map((el) => (el.innerText || '').trim()).filter(Boolean).slice(0, 20),
              links: document.querySelectorAll('a').length,
              images: document.querySelectorAll('img').length,
              forms: document.querySelectorAll('form').length,
            })"""
        )
    except Exception:
        metadata = {}
    return {"page": state, "metadata": metadata}


def _selector_for_details(details: dict[str, Any] | None) -> str:
    if not details:
        return ""
    if details.get("id"):
        return f"#{details['id']}"
    classes = details.get("classes") or []
    if classes:
        return "." + ".".join(classes[:2])
    return details.get("tag") or ""


async def inspect_element(
    page: Any,
    *,
    selector: str | None = None,
    ref: str | None = None,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    target = _resolve_selector(selector, ref)
    try:
        locator = page.locator(target).first
        details = await locator.evaluate(_INSPECT_ELEMENT_SCRIPT)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"Element inspection failed for '{target}': {exc}",
            operation="dom.inspect_element",
            recoverable=True,
        ) from exc
    if not details:
        raise BrowserError(
            BrowserErrorCode.SELECTOR_NOT_FOUND,
            f"No element found for '{target}'.",
            operation="dom.inspect_element",
            recoverable=True,
        )
    selector_hint = _selector_for_details(details)
    if ref and not selector:
        selector_hint = f'[data-kryth-ref="{ref}"]'
    return {
        "selector": target,
        "selector_hint": selector_hint,
        "ref": ref,
        "details": details,
        "properties": list(properties or []),
    }


async def inspect_point(
    page: Any,
    *,
    x: float,
    y: float,
    frame_width: int = 0,
    frame_height: int = 0,
    viewport_width: int = 0,
    viewport_height: int = 0,
) -> dict[str, Any]:
    vx, vy = x, y
    if frame_width > 0 and frame_height > 0:
        vw = viewport_width
        vh = viewport_height
        if not vw or not vh:
            size = page.viewport_size if getattr(page, "viewport_size", None) else None
            if isinstance(size, dict):
                vw = int(size.get("width") or 0)
                vh = int(size.get("height") or 0)
        if vw and vh:
            vx, vy = map_frame_point(
                x,
                y,
                frame_width=frame_width,
                frame_height=frame_height,
                viewport_width=vw,
                viewport_height=vh,
            )
    try:
        details = await page.evaluate(_INSPECT_POINT_SCRIPT, {"x": vx, "y": vy})
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.ACTION_FAILED,
            f"Point inspection failed: {exc}",
            operation="dom.inspect_point",
            recoverable=True,
        ) from exc
    if not details:
        return {"found": False, "x": vx, "y": vy}
    try:
        await page.evaluate(_CLEAR_HIGHLIGHT_SCRIPT)
    except Exception:
        pass
    try:
        await page.evaluate(
            """({ x, y }) => {
              const el = document.elementFromPoint(x, y);
              if (!el) return false;
              for (const old of Array.from(document.querySelectorAll('[data-kryth-selected="true"]'))) {
                old.style.outline = '';
                old.style.outlineOffset = '';
                old.removeAttribute('data-kryth-selected');
              }
              el.style.outline = '2px solid #2563eb';
              el.style.outlineOffset = '2px';
              el.setAttribute('data-kryth-selected', 'true');
              return true;
            }""",
            {"x": vx, "y": vy},
        )
    except Exception:
        pass
    return {
        "found": True,
        "x": vx,
        "y": vy,
        "selector_hint": _selector_for_details(details),
        "details": details,
    }


async def clear_highlight(page: Any) -> dict[str, Any]:
    try:
        await page.evaluate(_CLEAR_HIGHLIGHT_SCRIPT)
    except Exception:
        pass
    return {"cleared": True}
