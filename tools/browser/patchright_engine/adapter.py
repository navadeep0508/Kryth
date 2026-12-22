"""Adapter between the agent `browser` tool and the Patchright engine.

The agent-facing ``InternalBrowserTool`` speaks its own action vocabulary and
expects flat result fields (``url``, ``title``, ``text``, ``snapshot``,
``screenshot_path`` ...). The engine speaks a smaller vocabulary and returns a
nested ``{ok, action, result: {...}}`` envelope. This module translates both
directions so every tool action actually reaches the shared browser and every
engine failure carries a real, human-readable error message.
"""

from __future__ import annotations

import json
from typing import Any

# Tool action -> engine action for actions whose names differ.
_ACTION_ALIASES = {
    "refresh": "reload",
    "fill": "type",
    "press_key": "press",
    "create_tab": "new_tab",
    "upload_file": "upload_files",
    "get_elements": "snapshot",
    "get_accessibility_tree": "accessibility",
    "read_state": "page_state",
    "get_page_state": "page_state",
    "screenshot": "capture_screenshot",
}

# Engine actions that take no translation at all.
_PASSTHROUGH = {
    "start",
    "status",
    "new_tab",
    "close_tab",
    "switch_tab",
    "list_tabs",
    "navigate",
    "back",
    "forward",
    "reload",
    "snapshot",
    "click",
    "type",
    "press",
    "scroll",
    "evaluate",
    "frame",
    "inspect_page",
    "inspect_element",
    "inspect_point",
    "clear_highlight",
    "download",
    "resize_viewport",
    "stop",
}


def _split_ref(params: dict[str, Any]) -> dict[str, Any]:
    """Turn a ``@eN`` selector into an engine ref; keep CSS selectors as-is."""
    out = dict(params)
    selector = out.get("selector")
    if isinstance(selector, str):
        selector = selector.strip()
        if selector.startswith("@"):
            out.setdefault("ref", selector)
            out.pop("selector", None)
        else:
            out["selector"] = selector
    return out


def adapt_action(action: str, params: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Return ``(engine_action, engine_params)`` for a tool/bridge action."""
    name = str(action or "").strip().lower()
    raw = dict(params or {})
    # The CDP URL is consumed by the service, not by the engine action.
    raw.pop("cdp_ws_url", None)

    engine_action = _ACTION_ALIASES.get(name, name)
    out = _split_ref(raw)

    if name == "get_computed_styles":
        engine_action = "evaluate"
        if not str(out.get("script") or "").strip():
            try:
                from agent.harness.visual_quality import build_computed_styles_script

                out["script"] = build_computed_styles_script()
            except Exception:
                pass

    if name == "fill":
        out["clear"] = True
    if name in {"fill", "type"}:
        # `submit` presses Enter after typing.
        out["submit"] = bool(raw.get("submit", False))
    if name == "upload_file":
        path = raw.get("path")
        if path:
            out["paths"] = [str(path)]
        out.pop("path", None)
        out.setdefault("selector", raw.get("selector") or "")
    if name == "scroll" and ("direction" in raw or "amount" in raw):
        # Tool schema: direction up/down/top/bottom + amount px.
        direction = str(raw.get("direction") or "down").strip().lower()
        amount = abs(int(raw.get("amount") or 480))
        out.pop("amount", None)
        if direction not in {"up", "down", "top", "bottom"}:
            direction = "down"
        out["direction"] = direction
        if direction == "up":
            out["delta_y"] = -amount
            out["delta_x"] = 0
        elif direction == "down":
            out["delta_y"] = amount
            out["delta_x"] = 0
    if name == "wait":
        out["ms"] = int(raw.get("ms") or 1000)
    if name == "wait_for":
        if raw.get("timeout_ms") is not None:
            out["timeout_ms"] = int(raw["timeout_ms"])
    if engine_action in _PASSTHROUGH or engine_action in {
        "read_page",
        "select_option",
        "accessibility",
        "page_state",
        "wait",
        "wait_for",
        "verify",
        "capture_screenshot",
        "upload_files",
    }:
        return engine_action, out
    # Unknown engine action: let the engine reject it with its standard error.
    return engine_action, out


def _text_from_snapshot(inner: dict[str, Any]) -> str:
    lines = inner.get("lines")
    if isinstance(lines, list) and lines:
        return "\n".join(str(line) for line in lines)
    elements = inner.get("elements")
    if isinstance(elements, list):
        chunks = []
        for el in elements:
            if not isinstance(el, dict):
                continue
            label = el.get("text") or el.get("label") or ""
            chunks.append(f"{el.get('ref', '')} {el.get('tag', '')} {label}".strip())
        return "\n".join(chunks)
    return str(inner.get("snapshot") or inner.get("text") or "")


def adapt_result(action: str, result: dict[str, Any] | None) -> dict[str, Any]:
    """Flatten an engine envelope into the shape the tool expects.

    Keeps the original ``result`` key intact (bridge callers and tests read
    it) while mirroring every inner field at the top level.
    """
    name = str(action or "").strip().lower()
    if not isinstance(result, dict):
        return {
            "ok": False,
            "action": name,
            "error": "Browser engine returned no result.",
        }

    if not result.get("ok", False):
        message = (
            str(result.get("error") or "").strip()
            or str(result.get("message") or "").strip()
            or str(result.get("error_code") or "").strip()
            or "browser action failed"
        )
        return {**result, "ok": False, "action": name, "error": message, "message": message}

    inner = result.get("result")
    flat: dict[str, Any] = {**result, "action": name}
    if isinstance(inner, dict):
        flat.update(inner)

    if name in {"snapshot", "get_elements", "get_accessibility_tree"}:
        text = _text_from_snapshot(inner if isinstance(inner, dict) else {})
        flat["snapshot"] = text
        flat.setdefault("text", text)
        if not flat.get("url"):
            flat["url"] = inner.get("url") if isinstance(inner, dict) else ""
    elif name in {"read_page", "page_state", "read_state", "get_page_state"}:
        if name != "read_page" and isinstance(inner, dict):
            summary = {
                "url": inner.get("url"),
                "title": inner.get("title"),
                "ready_state": inner.get("ready_state"),
                "scroll": inner.get("scroll"),
                "viewport": inner.get("viewport"),
            }
            flat.setdefault("text", json.dumps(summary, ensure_ascii=False))
    elif name == "evaluate" or name == "get_computed_styles":
        value = inner.get("value") if isinstance(inner, dict) else None
        if "text" not in flat:
            if isinstance(value, str):
                flat["text"] = value
            elif value is None:
                flat["text"] = ""
            else:
                try:
                    flat["text"] = json.dumps(value, ensure_ascii=False)
                except (TypeError, ValueError):
                    flat["text"] = str(value)
    elif name in {"create_tab", "new_tab"}:
        tab = inner.get("tab") if isinstance(inner, dict) else None
        if isinstance(tab, dict):
            flat.update({k: v for k, v in tab.items() if k not in flat or flat.get(k) in (None, "")})
            flat["tab_id"] = tab.get("tab_id") or flat.get("tab_id")
            flat["url"] = tab.get("url") or flat.get("url")
            flat["title"] = tab.get("title") or flat.get("title")
        if isinstance(inner, dict) and inner.get("active_tab_id"):
            flat["tab_id"] = inner["active_tab_id"]
    elif name == "list_tabs":
        tabs = inner.get("tabs") if isinstance(inner, dict) else None
        if isinstance(tabs, list) and "text" not in flat:
            flat["text"] = "\n".join(
                f"{t.get('tab_id', '')} {t.get('title', '')} {t.get('url', '')}".strip()
                for t in tabs
                if isinstance(t, dict)
            )
    elif name in {"wait", "wait_for", "verify", "select_option", "press_key", "press"}:
        if "text" not in flat and isinstance(inner, dict):
            if name == "verify":
                flat["text"] = "Verification passed." if inner.get("verified") else "Verification failed."
            elif name == "wait_for":
                flat["text"] = "Wait condition met."

    # Surface navigation fields from the page state when the engine omitted them.
    return flat
