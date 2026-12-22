use crate::{AppState, BrowserRuntime};
use serde_json::{json, Value};
use std::sync::Arc;
use tauri::State;

fn rt(state: &AppState) -> Result<Arc<BrowserRuntime>, String> {
    crate::runtime_of(state)
}

/// Injected DOM picker controller. Installed into the active WebView2 page by
/// `browser_picker_start`. It renders its overlay inside a closed Shadow DOM
/// host so page CSS cannot affect KRYTH controls, and returns the selected
/// element payload through the awaited `Runtime.evaluate` promise.
const PICKER_CONTROLLER: &str = r##"(() => {
  const state = {
    active: false,
    hovered: null,
    selected: null,
    resolve: null,
    cfg: {},
    host: null,
    shadow: null,
    hl: null,
    tag: null,
    pin: null,
    pop: null,
    input: null,
    confirm: null,
    raf: null,
    listenersOn: false,
    cursorSaved: false,
    prevCursor: ""
  };

  function clamp(v, min, max) { return Math.max(min, Math.min(max, v)); }

  function injectShadow() {
    if (state.host && state.host.isConnected) return;
    const host = document.createElement("div");
    host.id = "kryth-picker-root";
    host.setAttribute("data-kryth-picker", "true");
    host.style.cssText = "all:initial;position:fixed;top:0;left:0;right:0;bottom:0;z-index:2147483647;pointer-events:none;";
    const shadow = host.attachShadow({ mode: "open" });
    // Build shadow DOM content programmatically with DOM APIs instead of
    // innerHTML. Pages that enforce Trusted Types (CSP
    // require-trusted-types-for) reject plain-string innerHTML on a
    // ShadowRoot; DOM construction avoids that entirely.
    const css = `
      :host { all: initial; }
      * { box-sizing: border-box; }
      .kp-hl { position: fixed; display: none; border: 1.5px solid #165DFF; background: rgba(22,93,255,0.08); border-radius: 3px; pointer-events: none; }
      .kp-hl.sel { background: rgba(22,93,255,0.10); box-shadow: 0 0 0 3px rgba(22,93,255,0.16); }
      .kp-tag { position: fixed; display: none; pointer-events: none; background: #165DFF; color: #fff; font: 500 11px/1.4 system-ui,-apple-system,Segoe UI,sans-serif; padding: 2px 6px; border-radius: 4px; white-space: nowrap; max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
      .kp-pin { position: fixed; display: none; width: 14px; height: 14px; border-radius: 50%; background: #165DFF; border: 2px solid #fff; box-shadow: 0 2px 6px rgba(22,93,255,0.45); pointer-events: none; transform: translate(-50%, -50%); }
      .kp-pop { position: fixed; display: none; pointer-events: auto; align-items: flex-end; gap: 8px; background: #ffffff; border: 1px solid rgba(15,23,42,0.12); border-radius: 12px; padding: 6px 6px 6px 10px; box-shadow: 0 10px 30px rgba(15,23,42,0.18); min-width: 220px; max-width: min(360px, calc(100vw - 16px)); }
      .kp-pop textarea { flex: 1 1 auto; min-width: 0; width: 100%; border: none; outline: none; resize: none; background: transparent; color: #0f172a; font: 400 13px/1.4 system-ui,-apple-system,Segoe UI,sans-serif; padding: 4px 0; max-height: 96px; }
      .kp-pop textarea::placeholder { color: #8a94a6; }
      .kp-btn { flex: 0 0 auto; width: 28px; height: 28px; border-radius: 50%; border: none; background: #165DFF; color: #fff; display: flex; align-items: center; justify-content: center; cursor: pointer; font-size: 14px; line-height: 1; padding: 0; }
      .kp-btn:disabled { opacity: 0.35; cursor: not-allowed; }
    `;
    const styleEl = document.createElement("style");
    styleEl.textContent = css;
    shadow.appendChild(styleEl);
    const hl = document.createElement("div"); hl.className = "kp-hl"; shadow.appendChild(hl);
    const tag = document.createElement("div"); tag.className = "kp-tag"; shadow.appendChild(tag);
    const pin = document.createElement("div"); pin.className = "kp-pin"; shadow.appendChild(pin);
    const pop = document.createElement("div"); pop.className = "kp-pop";
    const input = document.createElement("textarea");
    input.className = "kp-input"; input.rows = 1; input.placeholder = "Add a comment...";
    pop.appendChild(input);
    const btn = document.createElement("button");
    btn.className = "kp-btn"; btn.type = "button"; btn.setAttribute("aria-label", "Confirm"); btn.disabled = true; btn.textContent = "✓";
    pop.appendChild(btn);
    shadow.appendChild(pop);
    (document.documentElement || document.body).appendChild(host);
    state.host = host;
    state.shadow = shadow;
    state.hl = shadow.querySelector(".kp-hl");
    state.tag = shadow.querySelector(".kp-tag");
    state.pin = shadow.querySelector(".kp-pin");
    state.pop = shadow.querySelector(".kp-pop");
    state.input = shadow.querySelector(".kp-input");
    state.confirm = shadow.querySelector(".kp-btn");

    const stop = (e) => { e.stopPropagation(); };
    for (const type of ["pointerdown", "mousedown", "click", "dblclick", "keydown", "keyup"]) {
      state.pop.addEventListener(type, stop);
    }
    state.input.addEventListener("input", () => {
      state.confirm.disabled = state.input.value.trim().length === 0;
      state.input.style.height = "auto";
      state.input.style.height = Math.min(96, Math.max(24, state.input.scrollHeight)) + "px";
    });
    state.confirm.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      submit();
    });
    state.input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") { e.preventDefault(); resolvePending(null); return; }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submit();
      }
    });
    state.input.addEventListener("pointerdown", (e) => e.stopPropagation());
  }

  function isOverlayTarget(target, path) {
    if (!state.host) return false;
    if (target === state.host) return true;
    if (state.host.contains && state.host.contains(target)) return true;
    if (path && path.indexOf(state.host) >= 0) return true;
    if (target && target.closest && target.closest("#kryth-picker-root")) return true;
    return false;
  }

  const INTERACTIVE = 'a[href],button,input,select,textarea,label,[role="button"],[role="link"],[role="tab"],[role="menuitem"],[role="checkbox"],[role="radio"],[onclick],[contenteditable="true"]';

  function meaningful(el) {
    if (!el || el.nodeType !== 1) return null;
    if (isOverlayTarget(el, null)) return null;
    let cur = el;
    let best = null;
    for (let i = 0; i < 7 && cur && cur.nodeType === 1; i++) {
      if (isOverlayTarget(cur, null)) return null;
      const tag = (cur.tagName || "").toLowerCase();
      if (tag === "html" || tag === "body") break;
      const r = cur.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) { cur = cur.parentElement; continue; }
      if (cur.matches && cur.matches(INTERACTIVE)) {
        if (tag === "label" && cur.control) { best = cur.control; break; }
        best = cur;
        break;
      }
      const tooWide = r.width > window.innerWidth * 0.9;
      const tooTall = r.height > window.innerHeight * 0.9;
      if (!best && !tooWide && !tooTall) best = cur;
      if (r.width > window.innerWidth * 0.8 || r.height > window.innerHeight * 0.8) break;
      cur = cur.parentElement;
    }
    return best || el;
  }

  function esc(s) {
    if (window.CSS && typeof window.CSS.escape === "function") return window.CSS.escape(String(s));
    return String(s).replace(/[^a-zA-Z0-9_-]/g, "\\$&");
  }

  function uniqueSelector(el) {
    const tag = (el.tagName || "").toLowerCase();
    if (el.id) {
      const s = "#" + esc(el.id);
      try { if (document.querySelectorAll(s).length === 1) return s; } catch (e) {}
    }
    const attrs = ["data-testid", "data-test", "name", "aria-label", "role", "type", "placeholder"];
    for (const attr of attrs) {
      const v = el.getAttribute(attr);
      if (v && v.length <= 80) {
        const s = tag + "[" + attr + '="' + v.replace(/"/g, '\\"') + '"]';
        try { if (document.querySelectorAll(s).length === 1) return s; } catch (e) {}
      }
    }
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur.nodeType === 1 && cur !== document.documentElement && depth < 8) {
      const ctag = (cur.tagName || "").toLowerCase();
      if (ctag === "body" || ctag === "html") break;
      if (cur.id && parts.length === 0) {
        const s = "#" + esc(cur.id);
        try { if (document.querySelectorAll(s).length === 1) { parts.unshift(s); break; } } catch (e) {}
      }
      const parent = cur.parentElement;
      if (!parent) { parts.unshift(ctag); break; }
      const siblings = Array.from(parent.children).filter((c) => c.tagName === cur.tagName);
      const idx = siblings.indexOf(cur) + 1;
      parts.unshift(ctag + (siblings.length > 1 ? ":nth-of-type(" + idx + ")" : ""));
      cur = parent;
      depth += 1;
    }
    return parts.join(" > ") || tag;
  }

  function capture(el, comment) {
    const tag = (el.tagName || "").toLowerCase();
    const isPwd = tag === "input" && (el.getAttribute("type") || "").toLowerCase() === "password";
    let rawText = "";
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement) {
      rawText = el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.getAttribute("title") || "";
    } else {
      rawText = el.innerText || el.textContent || "";
    }
    const text = String(rawText).replace(/\s+/g, " ").trim().slice(0, 200);
    const attrs = {};
    for (const a of Array.from(el.attributes || [])) {
      const name = a.name.toLowerCase();
      if (name === "value" && (tag === "input" || tag === "textarea")) continue;
      if (name.indexOf("on") === 0) continue;
      attrs[name] = String(a.value).slice(0, 200);
    }
    let html = String(el.outerHTML || "");
    if (isPwd) html = html.replace(/\svalue="[^"]*"/i, "");
    html = html.slice(0, 1500);
    const r = el.getBoundingClientRect();
    const rect = { top: r.top, left: r.left, width: r.width, height: r.height };
    const bounds = { x: r.left, y: r.top, width: r.width, height: r.height, top: r.top, left: r.left, bottom: r.bottom, right: r.right };
    const id = "el_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
    let className = "";
    if (typeof el.className === "string") className = el.className.slice(0, 240);
    else if (el.getAttribute) className = (el.getAttribute("class") || "").slice(0, 240);
    return {
      id: id,
      type: "browser_element",
      browserSessionId: state.cfg.browserSessionId || "",
      tabId: state.cfg.tabId || "",
      url: location.href,
      pageTitle: document.title || "",
      selector: uniqueSelector(el),
      tagName: tag,
      tag: tag,
      idAttribute: el.id || "",
      className: className,
      role: el.getAttribute("role") || null,
      accessible_name: el.getAttribute("aria-label") || el.getAttribute("title") || el.getAttribute("alt") || null,
      text: text,
      outerHTML: html,
      rect: rect,
      bounds: bounds,
      attributes: attrs,
      comment: comment,
      createdAt: Date.now()
    };
  }

  function setBox(box, r, selected) {
    if (!box) return;
    box.style.display = "block";
    box.style.left = Math.max(0, r.left) + "px";
    box.style.top = Math.max(0, r.top) + "px";
    box.style.width = Math.max(0, r.width) + "px";
    box.style.height = Math.max(0, r.height) + "px";
    if (selected) box.classList.add("sel"); else box.classList.remove("sel");
  }

  function position() {
    if (!state.active) return;
    if (state.selected) {
      if (!state.selected.isConnected) {
        state.selected = null;
        if (state.hl) state.hl.style.display = "none";
        if (state.tag) state.tag.style.display = "none";
        if (state.pin) state.pin.style.display = "none";
        if (state.pop) state.pop.style.display = "none";
        return;
      }
      const r = state.selected.getBoundingClientRect();
      setBox(state.hl, r, true);
      if (state.tag) state.tag.style.display = "none";
      if (state.pin) {
        state.pin.style.display = "block";
        state.pin.style.left = clamp(r.left + r.width / 2, 8, window.innerWidth - 8) + "px";
        state.pin.style.top = clamp(r.top, 8, window.innerHeight - 8) + "px";
      }
      if (state.pop) {
        state.pop.style.display = "flex";
        const pw = state.pop.offsetWidth || 260;
        const ph = state.pop.offsetHeight || 44;
        let left = r.left + r.width / 2 - pw / 2;
        left = clamp(left, 8, Math.max(8, window.innerWidth - pw - 8));
        let top = r.bottom + 14;
        if (top + ph > window.innerHeight - 8) {
          top = r.top - ph - 14;
          if (top < 8) top = Math.max(8, window.innerHeight - ph - 8);
        }
        state.pop.style.left = left + "px";
        state.pop.style.top = top + "px";
      }
      return;
    }
    if (state.hovered && state.hovered.isConnected) {
      const r = state.hovered.getBoundingClientRect();
      setBox(state.hl, r, false);
      if (state.tag) {
        state.tag.style.display = "block";
        state.tag.textContent = "<" + (state.hovered.tagName || "").toLowerCase() + ">";
        const tw = state.tag.offsetWidth || 70;
        let tt = r.top - 20;
        if (tt < 4) tt = Math.min(window.innerHeight - 20, r.top + 4);
        state.tag.style.left = clamp(r.left, 4, Math.max(4, window.innerWidth - tw - 4)) + "px";
        state.tag.style.top = tt + "px";
      }
      if (state.pin) state.pin.style.display = "none";
      if (state.pop) state.pop.style.display = "none";
    } else {
      if (state.hl) state.hl.style.display = "none";
      if (state.tag) state.tag.style.display = "none";
      if (state.pin) state.pin.style.display = "none";
      if (state.pop) state.pop.style.display = "none";
    }
  }

  function loop() {
    position();
    if (state.active) state.raf = requestAnimationFrame(loop);
  }

  function onMove(e) {
    if (!state.active || state.selected) return;
    if (isOverlayTarget(e.target, null)) return;
    const at = document.elementFromPoint(e.clientX, e.clientY);
    if (!at || isOverlayTarget(at, null)) return;
    const target = meaningful(at);
    if (!target || target === state.hovered) return;
    state.hovered = target;
    position();
  }

  function onDown(e) {
    if (!state.active) return;
    if (e.button !== undefined && e.button !== 0) return;
    if (isOverlayTarget(e.target, e.composedPath ? e.composedPath() : null)) return;
    e.preventDefault();
    e.stopPropagation();
  }

  function onClick(e) {
    if (!state.active) return;
    const path = e.composedPath ? e.composedPath() : null;
    if (isOverlayTarget(e.target, path)) return;
    if (state.selected) {
      e.preventDefault();
      e.stopPropagation();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      return;
    }
    const at = document.elementFromPoint(e.clientX, e.clientY) || e.target;
    const target = meaningful(at);
    if (!target) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.stopImmediatePropagation) e.stopImmediatePropagation();
    state.selected = target;
    state.hovered = null;
    if (state.tag) state.tag.style.display = "none";
    position();
    if (state.input) {
      state.input.value = "";
      state.input.style.height = "24px";
      state.confirm.disabled = true;
      try { state.input.focus(); } catch (err) {}
    }
  }

  function onKey(e) {
    if (!state.active) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      resolvePending(null);
    }
  }

  function onScroll() {
    if (state.active) position();
  }

  function attachListeners() {
    if (state.listenersOn) return;
    document.addEventListener("pointermove", onMove, true);
    document.addEventListener("mousemove", onMove, true);
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("mousedown", onDown, true);
    document.addEventListener("click", onClick, true);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll, true);
    state.listenersOn = true;
  }

  function detachListeners() {
    if (!state.listenersOn) return;
    document.removeEventListener("pointermove", onMove, true);
    document.removeEventListener("mousemove", onMove, true);
    document.removeEventListener("pointerdown", onDown, true);
    document.removeEventListener("mousedown", onDown, true);
    document.removeEventListener("click", onClick, true);
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("scroll", onScroll, true);
    window.removeEventListener("resize", onScroll, true);
    state.listenersOn = false;
  }

  function removeHost() {
    if (state.raf) { cancelAnimationFrame(state.raf); state.raf = null; }
    if (state.host) { state.host.remove(); }
    state.host = null;
    state.shadow = null;
    state.hl = null;
    state.tag = null;
    state.pin = null;
    state.pop = null;
    state.input = null;
    state.confirm = null;
  }

  function teardown() {
    detachListeners();
    removeHost();
    state.hovered = null;
    state.selected = null;
    if (state.cursorSaved) {
      document.documentElement.style.cursor = state.prevCursor || "";
      state.cursorSaved = false;
    }
  }

  function resolvePending(value) {
    const r = state.resolve;
    state.resolve = null;
    state.active = false;
    teardown();
    if (typeof r === "function") r(value);
  }

  function submit() {
    if (!state.selected || !state.selected.isConnected) {
      resolvePending(null);
      return;
    }
    const comment = state.input ? state.input.value.trim() : "";
    if (!comment) return;
    const payload = capture(state.selected, comment);
    resolvePending({
      type: "kryth:browser-element-selected",
      version: 1,
      browserSessionId: state.cfg.browserSessionId || payload.browserSessionId || "",
      tabId: state.cfg.tabId || payload.tabId || "",
      payload: payload
    });
  }

  function activate(cfg) {
    return new Promise((resolve) => {
      if (state.active || state.resolve) {
        const old = state.resolve;
        state.resolve = null;
        state.active = false;
        teardown();
        if (typeof old === "function") old(null);
      }
      state.active = true;
      state.cfg = cfg || {};
      state.resolve = resolve;
      state.hovered = null;
      state.selected = null;
      injectShadow();
      attachListeners();
      if (!state.cursorSaved) {
        state.prevCursor = document.documentElement.style.cursor || "";
        state.cursorSaved = true;
      }
      document.documentElement.style.cursor = "crosshair";
      state.raf = requestAnimationFrame(loop);
      position();
    });
  }

  function deactivate() {
    if (state.active || state.resolve || state.host) resolvePending(null);
    teardown();
  }

  return { version: 1, activate: activate, deactivate: deactivate };
})()"##;

/// Install (if needed) and activate the Ask KRYTH DOM picker in the active
/// WebView2 page. Resolves with the validated selection envelope when the user
/// submits a comment, or `null` when the selection is cancelled.
#[tauri::command]
pub async fn browser_picker_start(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let cfg = json!({
        "browserSessionId": runtime.browser_id,
        "tabId": target_id,
    });
    let expr = format!(
        "(function() {{\n  const __cfg = {cfg};\n  if (!window.__krythPicker || window.__krythPicker.version !== 1) {{\n    window.__krythPicker = {controller};\n  }}\n  return window.__krythPicker.activate(__cfg);\n}})()",
        cfg = cfg,
        controller = PICKER_CONTROLLER,
    );
    let result = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({
                "expression": expr,
                "returnByValue": true,
                "awaitPromise": true,
            }),
            &session,
        )
        .await?;
    if let Some(ex) = result.get("exceptionDetails") {
        let message = ex
            .get("text")
            .and_then(|v| v.as_str())
            .unwrap_or("DOM picker failed to start");
        return Err(message.to_string());
    }
    Ok(result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(Value::Null))
}

/// Deactivate the Ask KRYTH DOM picker and remove all overlays and listeners.
/// Idempotent: safe to call when the picker is not installed or not active.
#[tauri::command]
pub async fn browser_picker_cancel(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
) -> Result<bool, String> {
    let runtime = rt(&state)?;
    let _ = &browser_id;
    let (_target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let expr = "(function(){ try { if (window.__krythPicker && typeof window.__krythPicker.deactivate === 'function') { window.__krythPicker.deactivate(); } return true; } catch (e) { return false; } })()";
    let result = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true }),
            &session,
        )
        .await?;
    Ok(result
        .get("result")
        .and_then(|r| r.get("value"))
        .and_then(|v| v.as_bool())
        .unwrap_or(false))
}
