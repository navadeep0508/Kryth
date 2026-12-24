//! Hybrid DOM + Vision + Independent Virtual Mouse for KRYTH's internal WebView2 pane.
//!
//! Architecture guarantees:
//! - Scoped strictly to KRYTH's internal right-side WebView2 pane via CDP.
//! - Zero OS mouse/keyboard APIs (no SendInput, SetCursorPos, or OS injection).
//! - Zero `innerHTML` / `outerHTML` in any injected script (Trusted Types & CSP safe).
//! - Active-tab generation token validated before every dispatch.
//! - Interaction-ownership guard pauses autonomous input while Ask KRYTH picker is active.
//! - Temporary Set-of-Mark overlays are always cleaned up, even on capture error.

use crate::{validate_generation, AppState, BrowserRuntime};
use serde_json::{json, Value};
use std::sync::Arc;
use tauri::State;

fn rt(state: &AppState) -> Result<Arc<BrowserRuntime>, String> {
    crate::runtime_of(state)
}

/// Ensure autonomous agent input is allowed (not paused by Ask KRYTH picker).
pub fn ensure_agent_owns_interaction(runtime: &BrowserRuntime) -> Result<(), String> {
    let owner = runtime
        .interaction_owner
        .read()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    if owner == "user" {
        return Err(
            "INTERACTION_PAUSED: Ask KRYTH element picker is active; autonomous browser input is paused until the picker is dismissed."
                .to_string(),
        );
    }
    Ok(())
}

/// Convert normalized (0..1000) coordinates to CSS viewport pixel coordinates.
pub fn norm_to_css_px(x: f64, y: f64, viewport_w: f64, viewport_h: f64) -> (f64, f64) {
    let cx = x.clamp(0.0, 1000.0);
    let cy = y.clamp(0.0, 1000.0);
    let vw = viewport_w.max(1.0);
    let vh = viewport_h.max(1.0);
    let px = (cx / 1000.0) * vw;
    let py = (cy / 1000.0) * vh;
    (px.clamp(0.0, vw), py.clamp(0.0, vh))
}

/// Map common key names to CDP Windows virtual key codes and `KeyboardEvent.code`.
pub fn key_virtual_code(key: &str) -> (i64, String) {
    match key {
        "Enter" => (13, "Enter".to_string()),
        "Escape" | "Esc" => (27, "Escape".to_string()),
        "Tab" => (9, "Tab".to_string()),
        "Backspace" => (8, "Backspace".to_string()),
        "Delete" | "Del" => (46, "Delete".to_string()),
        "ArrowUp" | "Up" => (38, "ArrowUp".to_string()),
        "ArrowDown" | "Down" => (40, "ArrowDown".to_string()),
        "ArrowLeft" | "Left" => (37, "ArrowLeft".to_string()),
        "ArrowRight" | "Right" => (39, "ArrowRight".to_string()),
        "Home" => (36, "Home".to_string()),
        "End" => (35, "End".to_string()),
        "PageUp" => (33, "PageUp".to_string()),
        "PageDown" => (34, "PageDown".to_string()),
        "Space" | " " => (32, "Space".to_string()),
        "Control" | "Ctrl" => (17, "ControlLeft".to_string()),
        "Shift" => (16, "ShiftLeft".to_string()),
        "Alt" => (18, "AltLeft".to_string()),
        "Meta" | "Cmd" | "Command" => (91, "MetaLeft".to_string()),
        k if k.len() == 1 => {
            let ch = k.chars().next().unwrap();
            if ch.is_ascii_alphabetic() {
                let upper = ch.to_ascii_uppercase();
                (upper as i64, format!("Key{upper}"))
            } else if ch.is_ascii_digit() {
                (ch as i64, format!("Digit{ch}"))
            } else {
                (0, String::new())
            }
        }
        k if k.starts_with('F') || k.starts_with('f') => {
            if let Ok(n) = k[1..].parse::<i64>() {
                if (1..=12).contains(&n) {
                    return (111 + n, format!("F{n}"));
                }
            }
            (0, String::new())
        }
        _ => (0, String::new()),
    }
}

/// Parsed keyboard chord: CDP modifier bitmask (Alt=1, Ctrl=2, Meta=4, Shift=8),
/// ordered modifier keys to hold, and the primary key.
#[derive(Debug, PartialEq, Eq)]
pub struct ParsedChord {
    pub modifiers: i64,
    pub modifier_keys: Vec<&'static str>,
    pub key: String,
}

/// Parse a key or chord string such as `"Enter"`, `"Control+a"`, `"Ctrl+Shift+T"`.
pub fn parse_chord(raw: &str) -> ParsedChord {
    let trimmed = raw.trim();
    if !trimmed.contains('+') || trimmed == "+" {
        return ParsedChord {
            modifiers: 0,
            modifier_keys: Vec::new(),
            key: trimmed.to_string(),
        };
    }
    let parts: Vec<&str> = trimmed.split('+').map(str::trim).filter(|s| !s.is_empty()).collect();
    if parts.is_empty() {
        return ParsedChord {
            modifiers: 0,
            modifier_keys: Vec::new(),
            key: trimmed.to_string(),
        };
    }
    let mut modifiers = 0i64;
    let mut modifier_keys: Vec<&'static str> = Vec::new();
    let main_key = parts[parts.len() - 1].to_string();
    for part in &parts[..parts.len() - 1] {
        match part.to_ascii_lowercase().as_str() {
            "alt" | "option" => {
                if modifiers & 1 == 0 {
                    modifiers |= 1;
                    modifier_keys.push("Alt");
                }
            }
            "ctrl" | "control" => {
                if modifiers & 2 == 0 {
                    modifiers |= 2;
                    modifier_keys.push("Control");
                }
            }
            "meta" | "cmd" | "command" | "win" | "super" => {
                if modifiers & 4 == 0 {
                    modifiers |= 4;
                    modifier_keys.push("Meta");
                }
            }
            "shift" => {
                if modifiers & 8 == 0 {
                    modifiers |= 8;
                    modifier_keys.push("Shift");
                }
            }
            _ => {}
        }
    }
    ParsedChord {
        modifiers,
        modifier_keys,
        key: main_key,
    }
}

/// Compute intermediate points for a smooth ease-in-out drag gesture (ends exactly at destination).
pub fn interpolate_drag_points(x1: f64, y1: f64, x2: f64, y2: f64, steps: usize) -> Vec<(f64, f64)> {
    let n = steps.clamp(1, 40);
    (1..=n)
        .map(|i| {
            let t = i as f64 / n as f64;
            // Smoothstep ease-in-out: 3t^2 - 2t^3 (natural acceleration/deceleration).
            let eased = t * t * (3.0 - 2.0 * t);
            (x1 + (x2 - x1) * eased, y1 + (y2 - y1) * eased)
        })
        .collect()
}

/// Interactive Accessibility roles eligible for `browser_get_ax_elements`.
pub fn is_interactive_ax_role(role: &str) -> bool {
    matches!(
        role.to_ascii_lowercase().as_str(),
        "button"
            | "link"
            | "textbox"
            | "searchbox"
            | "combobox"
            | "listbox"
            | "option"
            | "menuitem"
            | "menuitemcheckbox"
            | "menuitemradio"
            | "tab"
            | "checkbox"
            | "radio"
            | "switch"
            | "slider"
            | "spinbutton"
            | "treeitem"
    )
}

/// Persistent, Trusted-Types-safe DOM extractor.
/// Exposes `window.__krythElements` with:
/// - `extract()` -> `{ url, title, state_id, generation, viewport, elements, frames }`
/// - `resolve(refId, expectedGen?)` -> live bounding rect & center in CSS viewport px
/// - `version` -> 2
///
/// Recursively traverses `document.body`, open `shadowRoot` trees, and
/// same-origin `iframe.contentDocument` trees. Cross-origin frames are flagged
/// with `needs_vision: true` without throwing.
pub const DOM_EXTRACTOR_SCRIPT: &str = r##"(() => {
  if (window.__krythElements && window.__krythElements.version === 2 && typeof window.__krythElements.getEl === 'function') {
    return true;
  }

  const INTERACTIVE_SELECTOR = [
    'a',
    'button',
    'input',
    'textarea',
    'select',
    '[role="button"]',
    '[role="link"]',
    '[role="textbox"]',
    '[role="menuitem"]',
    '[tabindex]:not([tabindex="-1"])',
    '[contenteditable="true"]'
  ].join(',');

  const MAX_ELEMENTS = 200;
  const MAX_LABEL_LEN = 120;
  const MAX_DEPTH = 12;

  let _generation = 0;
  let _lastSignature = '';
  let _lastStateId = '';
  let _refMap = new Map();
  let _lastElements = [];
  let _lastFrames = [];

  function clamp(v, min, max) {
    return Math.max(min, Math.min(max, v));
  }

  function normText(raw) {
    if (!raw) return '';
    return String(raw).replace(/\s+/g, ' ').trim().slice(0, MAX_LABEL_LEN);
  }

  function isVisible(el, win, vw, vh, ox, oy) {
    if (!el || !el.isConnected) return false;
    const tag = (el.tagName || '').toLowerCase();
    if (tag === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'hidden') return false;
    if (el.disabled === true && tag !== 'button') return false;
    if (el.getAttribute('aria-hidden') === 'true') return false;
    const r = el.getBoundingClientRect();
    if (!r || r.width < 8 || r.height < 8) return false;
    // Must intersect the top-level viewport (accounting for same-origin iframe offset)
    const offsetX = ox || 0;
    const offsetY = oy || 0;
    if ((offsetX + r.right) <= 0 || (offsetY + r.bottom) <= 0 || (offsetX + r.left) >= vw || (offsetY + r.top) >= vh) return false;
    let st = null;
    try { st = win.getComputedStyle(el); } catch (e) { return false; }
    if (!st) return true;
    if (st.display === 'none' || st.visibility === 'hidden' || st.visibility === 'collapse') return false;
    if (st.opacity === '0' || st.pointerEvents === 'none') return false;
    return true;
  }

  function resolveLabel(el, doc) {
    // Exact priority order:
    // 1. aria-label
    const ariaLabel = normText(el.getAttribute && el.getAttribute('aria-label'));
    if (ariaLabel) return ariaLabel;
    // 2. aria-labelledby target text
    const labelledBy = el.getAttribute && el.getAttribute('aria-labelledby');
    if (labelledBy && doc && doc.getElementById) {
      const parts = [];
      for (const id of String(labelledBy).trim().split(/\s+/)) {
        const target = doc.getElementById(id);
        if (target) {
          const t = normText(target.innerText || target.textContent);
          if (t) parts.push(t);
        }
      }
      const joined = normText(parts.join(' '));
      if (joined) return joined;
    }
    // 3. title
    const title = normText(el.getAttribute && el.getAttribute('title'));
    if (title) return title;
    // 4. nested svg title
    if (el.querySelector) {
      try {
        const svgTitle = el.querySelector('svg title');
        if (svgTitle) {
          const t = normText(svgTitle.textContent);
          if (t) return t;
        }
      } catch (e) {}
    }
    // 5. innerText
    const inner = normText(el.innerText);
    if (inner) return inner;
    // 6. textContent
    const text = normText(el.textContent);
    if (text) return text;
    // 7. alt
    const alt = normText(el.getAttribute && el.getAttribute('alt'));
    if (alt) return alt;
    // 8. placeholder
    const ph = normText(el.getAttribute && el.getAttribute('placeholder'));
    if (ph) return ph;
    // 9. tagName
    return (el.tagName || 'element').toLowerCase();
  }

  function isInteractive(el, win) {
    if (!el || el.nodeType !== 1) return false;
    if (el.id === '__kryth_virtual_cursor' || el.id === '__kryth_som_layer' || el.id === 'kryth-picker-root') {
      return false;
    }
    const tag = (el.tagName || '').toLowerCase();
    // Skip custom element containers (tag name contains '-') unless they have
    // an explicit interactive role or are focusable via tabindex.
    // Custom elements like <ytd-searchbox> are containers; the real <input> is inside their shadowRoot.
    const isCustomElement = tag.includes('-');
    const hasExplicitInteractiveRole = el.matches && el.matches('[role="button"],[role="link"],[role="textbox"],[role="menuitem"],[role="search"],[role="combobox"],[role="listbox"],[role="option"],[role="tab"],[role="checkbox"],[role="radio"],[role="switch"],[role="slider"],[role="spinbutton"],[role="treeitem"]');
    const isFocusableViaTabindex = el.hasAttribute && el.hasAttribute('tabindex') && el.getAttribute('tabindex') !== '-1';
    if (isCustomElement && !hasExplicitInteractiveRole && !isFocusableViaTabindex) {
      return false;
    }
    try {
      if (el.matches && el.matches(INTERACTIVE_SELECTOR)) return true;
    } catch (e) {}
    try {
      const st = win.getComputedStyle(el);
      if (st && st.cursor === 'pointer') {
        if (tag !== 'html' && tag !== 'body') {
          // CSS `cursor: pointer` is inherited by every child <div>/<span>/<img>
          // inside buttons and links. Skip descendants that only inherit it so
          // snapshots contain real controls instead of wrapper spam.
          const parent = el.parentElement;
          if (parent) {
            if (parent.closest && parent.closest(INTERACTIVE_SELECTOR)) {
              return false;
            }
            const pSt = win.getComputedStyle(parent);
            if (pSt && pSt.cursor === 'pointer') {
              return false;
            }
          }
          return true;
        }
      }
    } catch (e) {}
    return false;
  }

  function isDecorative(el, label, tag) {
    if (tag === 'a' || tag === 'button' || tag === 'input' || tag === 'textarea' || tag === 'select') {
      return false;
    }
    const role = (el.getAttribute && el.getAttribute('role')) || '';
    if (role) return false;
    // Keep icon-only interactive controls that have svg/img/button children or label
    if (el.querySelector && el.querySelector('svg, img, canvas')) return false;
    if (label && label !== tag) return false;
    return false;
  }

  function collectFromRoot(root, doc, win, frameOffsetX, frameOffsetY, frameIdx, visitedRoots, seenEls, out, frames, depth) {
    if (!root || depth > MAX_DEPTH || out.length >= MAX_ELEMENTS) return;
    if (visitedRoots.has(root)) return;
    visitedRoots.add(root);

    const vw = window.innerWidth || 1;
    const vh = window.innerHeight || 1;

    const walker = (node) => {
      if (!node || out.length >= MAX_ELEMENTS) return;
      if (node.nodeType === 1) {
        if (node.id === '__kryth_virtual_cursor' || node.id === '__kryth_som_layer' || node.id === 'kryth-picker-root') {
          return;
        }
        const tag = (node.tagName || '').toLowerCase();

        // Traverse open shadowRoot
        if (node.shadowRoot) {
          collectFromRoot(node.shadowRoot, doc, win, frameOffsetX, frameOffsetY, frameIdx, visitedRoots, seenEls, out, frames, depth + 1);
        }

        // Traverse same-origin iframe; mark cross-origin as needs_vision
        if (tag === 'iframe') {
          const rect = node.getBoundingClientRect();
          const src = node.getAttribute('src') || '';
          let sameOrigin = false;
          let childDoc = null;
          let childWin = null;
          try {
            childDoc = node.contentDocument;
            childWin = node.contentWindow;
            if (childDoc && childWin && childDoc.body) {
              sameOrigin = true;
            }
          } catch (e) {
            sameOrigin = false;
          }
          const idx = frames.length;
          frames.push({
            index: idx,
            src: String(src).slice(0, 200),
            same_origin: sameOrigin,
            needs_vision: !sameOrigin,
            x: Math.round(frameOffsetX + rect.left),
            y: Math.round(frameOffsetY + rect.top),
            width: Math.round(rect.width),
            height: Math.round(rect.height)
          });
          if (sameOrigin && childDoc && childDoc.body) {
            collectFromRoot(
              childDoc.body,
              childDoc,
              childWin,
              frameOffsetX + rect.left,
              frameOffsetY + rect.top,
              idx,
              visitedRoots,
              seenEls,
              out,
              frames,
              depth + 1
            );
          }
          return;
        }

        if (!seenEls.has(node) && isInteractive(node, win) && isVisible(node, win, vw, vh, frameOffsetX, frameOffsetY)) {
          const r = node.getBoundingClientRect();
          const cx = frameOffsetX + r.left + r.width / 2;
          const cy = frameOffsetY + r.top + r.height / 2;
          if (cx >= 0 && cy >= 0 && cx <= vw && cy <= vh) {
            const label = resolveLabel(node, doc);
            if (!isDecorative(node, label, tag)) {
              seenEls.add(node);
              const xNorm = clamp(Math.round((cx / vw) * 1000), 0, 1000);
              const yNorm = clamp(Math.round((cy / vh) * 1000), 0, 1000);
              const role = (node.getAttribute && node.getAttribute('role')) || '';
              out.push({
                el: node,
                tag: tag,
                role: role,
                label: label,
                x_norm: xNorm,
                y_norm: yNorm,
                frame_index: frameIdx,
                frame_offset_x: frameOffsetX,
                frame_offset_y: frameOffsetY
              });
            }
          }
        }
      }

      const children = node.children;
      if (children) {
        for (let i = 0; i < children.length && out.length < MAX_ELEMENTS; i++) {
          walker(children[i]);
        }
      }
    };

    walker(root);
  }

  function extract() {
    const body = document.body || document.documentElement;
    const visitedRoots = new WeakSet();
    const seenEls = new WeakSet();
    const raw = [];
    const frames = [];
    if (body) {
      collectFromRoot(body, document, window, 0, 0, 0, visitedRoots, seenEls, raw, frames, 0);
    }

    const sigParts = [
      location.href || '',
      Math.round(window.scrollX || 0),
      Math.round(window.scrollY || 0),
      window.innerWidth || 0,
      window.innerHeight || 0,
      raw.length
    ];
    for (let i = 0; i < Math.min(raw.length, 40); i++) {
      const it = raw[i];
      sigParts.push(it.tag + ':' + it.label.slice(0, 20) + ':' + it.x_norm + ',' + it.y_norm);
    }
    const sig = sigParts.join('|');
    if (sig !== _lastSignature) {
      _generation += 1;
      _lastSignature = sig;
      _lastStateId = 'g' + _generation + ':' + (location.href || '').slice(0, 80);
    }

    const newMap = new Map();
    const elements = [];
    for (let i = 0; i < raw.length; i++) {
      const item = raw[i];
      const id = '@e' + (i + 1);
      try {
        item.el.setAttribute('data-kryth-ref', id);
      } catch (e) {}
      newMap.set(id, {
        el: item.el,
        frameOffsetX: item.frame_offset_x,
        frameOffsetY: item.frame_offset_y
      });
      elements.push({
        id: id,
        ref: id,
        tag: item.tag,
        role: item.role,
        label: item.label,
        x_norm: item.x_norm,
        y_norm: item.y_norm,
        frame_index: item.frame_index
      });
    }

    _refMap = newMap;
    _lastElements = elements;
    _lastFrames = frames;

    return {
      url: location.href || '',
      title: document.title || '',
      state_id: _lastStateId,
      generation: _generation,
      viewport: {
        width: window.innerWidth || 0,
        height: window.innerHeight || 0,
        dpr: window.devicePixelRatio || 1,
        scroll_x: Math.round(window.scrollX || 0),
        scroll_y: Math.round(window.scrollY || 0)
      },
      elements: elements,
      frames: frames
    };
  }

  function resolve(refId, expectedGen) {
    if (typeof expectedGen === 'number' && expectedGen > 0 && expectedGen !== _generation) {
      return {
        ok: false,
        code: 'STALE_ELEMENT_REFERENCE',
        error: 'Registry generation mismatch (expected ' + expectedGen + ', current ' + _generation + '). Re-run get_elements or snapshot.'
      };
    }
    const entry = _refMap.get(refId);
    let el = entry ? entry.el : null;
    let ox = entry ? entry.frameOffsetX : 0;
    let oy = entry ? entry.frameOffsetY : 0;
    if (!el || !el.isConnected) {
      return {
        ok: false,
        code: 'STALE_ELEMENT_REFERENCE',
        error: 'Element reference ' + refId + ' is no longer connected to the DOM. Re-run get_elements or snapshot.'
      };
    }
    const r = el.getBoundingClientRect();
    if (!r || r.width < 1 || r.height < 1) {
      return {
        ok: false,
        code: 'ELEMENT_HIDDEN',
        error: 'Element ' + refId + ' has zero dimensions or is hidden.'
      };
    }
    const vw = window.innerWidth || 1;
    const vh = window.innerHeight || 1;
    const px = clamp(ox + r.left + r.width / 2, 0, vw);
    const py = clamp(oy + r.top + r.height / 2, 0, vh);
    return {
      ok: true,
      id: refId,
      tag: (el.tagName || '').toLowerCase(),
      label: resolveLabel(el, el.ownerDocument || document),
      px: px,
      py: py,
      x_norm: clamp(Math.round((px / vw) * 1000), 0, 1000),
      y_norm: clamp(Math.round((py / vh) * 1000), 0, 1000),
      generation: _generation,
      rect: {
        left: Math.round(ox + r.left),
        top: Math.round(oy + r.top),
        width: Math.round(r.width),
        height: Math.round(r.height)
      }
    };
  }

  function last() {
    return {
      generation: _generation,
      state_id: _lastStateId,
      elements: _lastElements,
      frames: _lastFrames
    };
  }

  function getEl(refId) {
    const entry = _refMap.get(refId);
    if (entry && entry.el && entry.el.isConnected) return entry.el;
    return null;
  }

  window.__krythElements = {
    version: 2,
    extract: extract,
    resolve: resolve,
    getEl: getEl,
    last: last
  };
  return true;
})()"##;

/// Trusted-Types-safe blue SVG virtual cursor (`#__kryth_virtual_cursor`).
/// Strictly visual inside the webpage: `pointer-events: none`, `z-index: 2147483647`.
/// Never uses `innerHTML`.
pub const VIRTUAL_CURSOR_SCRIPT: &str = r##"(() => {
  if (window.__krythCursor && window.__krythCursor.version === 1) {
    return true;
  }

  const CURSOR_ID = '__kryth_virtual_cursor';
  const SVG_NS = 'http://www.w3.org/2000/svg';
  let host = null;
  let rippleEl = null;
  let rippleTimer = null;

  function ensure() {
    const existing = document.getElementById(CURSOR_ID);
    if (existing && existing.isConnected) {
      host = existing;
      rippleEl = existing.querySelector('[data-kryth-ripple="true"]');
      return host;
    }
    const el = document.createElement('div');
    el.id = CURSOR_ID;
    el.setAttribute('aria-hidden', 'true');
    el.style.position = 'fixed';
    el.style.left = '0px';
    el.style.top = '0px';
    el.style.width = '24px';
    el.style.height = '24px';
    el.style.pointerEvents = 'none';
    el.style.zIndex = '2147483647';
    el.style.transform = 'translate3d(-100px, -100px, 0)';
    el.style.transition = 'transform 140ms cubic-bezier(0.22, 1, 0.36, 1), opacity 120ms ease';
    el.style.opacity = '1';

    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('width', '24');
    svg.setAttribute('height', '24');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.style.display = 'block';
    svg.style.pointerEvents = 'none';
    svg.style.filter = 'drop-shadow(0 2px 4px rgba(15, 23, 42, 0.35))';

    const path = document.createElementNS(SVG_NS, 'path');
    path.setAttribute('d', 'M3 2L19 10.5L11.5 12.5L9.5 20L3 2Z');
    path.setAttribute('fill', '#165DFF');
    path.setAttribute('stroke', '#FFFFFF');
    path.setAttribute('stroke-width', '1.8');
    path.setAttribute('stroke-linejoin', 'round');
    svg.appendChild(path);
    el.appendChild(svg);

    const ripple = document.createElement('div');
    ripple.setAttribute('data-kryth-ripple', 'true');
    ripple.style.position = 'absolute';
    ripple.style.left = '2px';
    ripple.style.top = '2px';
    ripple.style.width = '24px';
    ripple.style.height = '24px';
    ripple.style.marginLeft = '-12px';
    ripple.style.marginTop = '-12px';
    ripple.style.borderRadius = '50%';
    ripple.style.border = '2px solid #165DFF';
    ripple.style.background = 'rgba(22, 93, 255, 0.22)';
    ripple.style.pointerEvents = 'none';
    ripple.style.opacity = '0';
    ripple.style.transform = 'scale(0.3)';
    ripple.style.transition = 'transform 260ms ease-out, opacity 260ms ease-out';
    el.appendChild(ripple);

    (document.documentElement || document.body).appendChild(el);
    host = el;
    rippleEl = ripple;
    return el;
  }

  function move(px, py) {
    const el = ensure();
    el.style.opacity = '1';
    el.style.display = 'block';
    const x = Math.max(0, Math.round(Number(px) || 0));
    const y = Math.max(0, Math.round(Number(py) || 0));
    el.style.transform = 'translate3d(' + x + 'px, ' + y + 'px, 0)';
    return { x: x, y: y };
  }

  function ripple(px, py) {
    move(px, py);
    if (!rippleEl) return;
    if (rippleTimer) clearTimeout(rippleTimer);
    rippleEl.style.transition = 'none';
    rippleEl.style.opacity = '0.9';
    rippleEl.style.transform = 'scale(0.35)';
    void rippleEl.offsetWidth;
    rippleEl.style.transition = 'transform 260ms ease-out, opacity 260ms ease-out';
    rippleEl.style.opacity = '0';
    rippleEl.style.transform = 'scale(1.65)';
    rippleTimer = setTimeout(() => {
      if (rippleEl) {
        rippleEl.style.opacity = '0';
        rippleEl.style.transform = 'scale(0.3)';
      }
    }, 280);
  }

  function hide() {
    const el = document.getElementById(CURSOR_ID);
    if (el) el.style.display = 'none';
  }

  function show() {
    const el = ensure();
    el.style.display = 'block';
    el.style.opacity = '1';
  }

  function remove() {
    if (rippleTimer) { clearTimeout(rippleTimer); rippleTimer = null; }
    const el = document.getElementById(CURSOR_ID);
    if (el && el.remove) el.remove();
    host = null;
    rippleEl = null;
  }

  window.__krythCursor = { version: 1, move, ripple, hide, show, remove };
  return true;
})()"##;

/// Trusted-Types-safe Set-of-Mark overlay renderer (`#__kryth_som_layer`).
/// Uses pure DOM APIs and `textContent`. Never uses `innerHTML`.
pub const SOM_SHOW_SCRIPT: &str = r##"(() => {
  const existing = document.getElementById('__kryth_som_layer');
  if (existing && existing.remove) existing.remove();

  if (!window.__krythElements || typeof window.__krythElements.extract !== 'function') {
    return { ok: false, error: 'DOM extractor not installed' };
  }
  const snap = window.__krythElements.extract();
  const layer = document.createElement('div');
  layer.id = '__kryth_som_layer';
  layer.setAttribute('aria-hidden', 'true');
  layer.style.position = 'fixed';
  layer.style.left = '0';
  layer.style.top = '0';
  layer.style.width = '100vw';
  layer.style.height = '100vh';
  layer.style.pointerEvents = 'none';
  layer.style.zIndex = '2147483645';

  const vw = window.innerWidth || 1;
  const vh = window.innerHeight || 1;
  const mapping = {};

  for (const el of (snap.elements || [])) {
    const px = Math.max(0, Math.min(vw - 24, (el.x_norm / 1000) * vw));
    const py = Math.max(0, Math.min(vh - 18, (el.y_norm / 1000) * vh));
    const badge = document.createElement('div');
    badge.textContent = el.id.replace('@e', '');
    badge.style.position = 'fixed';
    badge.style.left = Math.round(px) + 'px';
    badge.style.top = Math.round(py) + 'px';
    badge.style.transform = 'translate(-50%, -50%)';
    badge.style.background = '#165DFF';
    badge.style.color = '#FFFFFF';
    badge.style.border = '1.5px solid #FFFFFF';
    badge.style.borderRadius = '4px';
    badge.style.padding = '1px 4px';
    badge.style.fontFamily = 'system-ui, -apple-system, Segoe UI, sans-serif';
    badge.style.fontSize = '10px';
    badge.style.fontWeight = '700';
    badge.style.lineHeight = '1.2';
    badge.style.boxShadow = '0 1px 4px rgba(15, 23, 42, 0.4)';
    badge.style.pointerEvents = 'none';
    layer.appendChild(badge);
    mapping[el.id] = el.label;
  }

  (document.documentElement || document.body).appendChild(layer);
  return { ok: true, snapshot: snap, mapping: mapping };
})()"##;

/// Guaranteed cleanup script for the temporary SoM overlay.
pub const SOM_HIDE_SCRIPT: &str = r##"(() => {
  const el = document.getElementById('__kryth_som_layer');
  if (el && el.remove) { el.remove(); return true; }
  return false;
})()"##;

async fn ensure_extractor(runtime: &BrowserRuntime, session: &str) -> Result<(), String> {
    let expr = format!(
        "(function(){{ if (!window.__krythElements || window.__krythElements.version !== 2 || typeof window.__krythElements.getEl !== 'function') {{ {DOM_EXTRACTOR_SCRIPT}; }} return true; }})()"
    );
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true }),
            session,
        )
        .await?;
    Ok(())
}

async fn ensure_cursor(runtime: &BrowserRuntime, session: &str) -> Result<(), String> {
    let expr = format!(
        "(function(){{ if (!window.__krythCursor || window.__krythCursor.version !== 1) {{ {VIRTUAL_CURSOR_SCRIPT}; }} return true; }})()"
    );
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true }),
            session,
        )
        .await?;
    Ok(())
}

async fn read_viewport(runtime: &BrowserRuntime, session: &str) -> Result<(f64, f64), String> {
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({
                "expression": "({ w: window.innerWidth || 1, h: window.innerHeight || 1 })",
                "returnByValue": true,
            }),
            session,
        )
        .await?;
    let val = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or_default();
    let w = val.get("w").and_then(|v| v.as_f64()).unwrap_or(1280.0);
    let h = val.get("h").and_then(|v| v.as_f64()).unwrap_or(800.0);
    Ok((w, h))
}

async fn move_cursor_and_optional_ripple(
    runtime: &BrowserRuntime,
    session: &str,
    px: f64,
    py: f64,
    ripple: bool,
) {
    let _ = ensure_cursor(runtime, session).await;
    let fn_name = if ripple { "ripple" } else { "move" };
    let expr = format!(
        "(function(){{ if (window.__krythCursor) window.__krythCursor.{fn_name}({px:.1}, {py:.1}); return true; }})()"
    );
    let _ = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true }),
            session,
        )
        .await;
}

/// Set interaction ownership (`"user"` when Ask KRYTH picker is active, `"agent"` otherwise).
/// When `"user"` takes ownership, the virtual cursor is hidden immediately.
#[tauri::command]
pub async fn browser_set_interaction_owner(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    owner: String,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    let _ = &browser_id;
    let normalized = if owner.eq_ignore_ascii_case("user") {
        "user"
    } else {
        "agent"
    };
    {
        let mut slot = runtime
            .interaction_owner
            .write()
            .unwrap_or_else(|e| e.into_inner());
        *slot = normalized.to_string();
    }
    if let Ok((_tid, session)) = crate::session_of(&runtime, tab_id.as_deref()) {
        let js = if normalized == "user" {
            "(function(){ if (window.__krythCursor) window.__krythCursor.hide(); return true; })()"
        } else {
            "(function(){ if (window.__krythCursor) window.__krythCursor.show(); return true; })()"
        };
        let _ = runtime
            .cdp
            .send_session(
                crate::browser::cdp::runtime::EVALUATE,
                json!({ "expression": js, "returnByValue": true }),
                &session,
            )
            .await;
    }
    Ok(json!({ "ok": true, "owner": normalized }))
}

/// Structured, compact page snapshot using `window.__krythElements`.
/// Returns URL, title, state_id, generation, viewport, interactive elements, and frame metadata.
/// Never returns raw `<head>` or script HTML.
#[tauri::command]
pub async fn browser_snapshot_structured(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    ensure_extractor(&runtime, &session).await?;
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({
                "expression": "window.__krythElements.extract()",
                "returnByValue": true,
            }),
            &session,
        )
        .await?;
    if let Some(ex) = res.get("exceptionDetails") {
        let msg = ex
            .get("text")
            .and_then(|v| v.as_str())
            .unwrap_or("Snapshot extraction failed");
        return Ok(json!({ "ok": false, "tab_id": target_id, "error": msg }));
    }
    let val = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    let mut obj = val.as_object().cloned().unwrap_or_default();
    obj.insert("ok".to_string(), json!(true));
    obj.insert("tab_id".to_string(), json!(target_id));
    Ok(Value::Object(obj))
}

/// Move the independent blue virtual cursor and dispatch CDP `mouseMoved`.
#[tauri::command]
pub async fn browser_mouse_move(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    x: f64,
    y: f64,
    normalized: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let (vw, vh) = read_viewport(&runtime, &session).await?;
    let (px, py) = if normalized.unwrap_or(true) {
        norm_to_css_px(x, y, vw, vh)
    } else {
        (x.clamp(0.0, vw), y.clamp(0.0, vh))
    };
    move_cursor_and_optional_ripple(&runtime, &session, px, py, false).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": px, "y": py }),
            &session,
        )
        .await?;
    Ok(json!({ "ok": true, "tab_id": target_id, "px": px, "py": py }))
}

/// Move the blue virtual cursor, show ripple, and dispatch CDP mouse press/release.
#[tauri::command]
pub async fn browser_mouse_click(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    x: f64,
    y: f64,
    button: Option<String>,
    clicks: Option<i64>,
    normalized: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let (vw, vh) = read_viewport(&runtime, &session).await?;
    let (px, py) = if normalized.unwrap_or(true) {
        norm_to_css_px(x, y, vw, vh)
    } else {
        (x.clamp(0.0, vw), y.clamp(0.0, vh))
    };
    let btn = button.unwrap_or_else(|| "left".to_string());
    let click_count = clicks.unwrap_or(1).clamp(1, 3);
    move_cursor_and_optional_ripple(&runtime, &session, px, py, true).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": px, "y": py }),
            &session,
        )
        .await?;
    for c in 1..=click_count {
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
                json!({ "type": "mousePressed", "x": px, "y": py, "button": btn, "clickCount": c }),
                &session,
            )
            .await?;
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
                json!({ "type": "mouseReleased", "x": px, "y": py, "button": btn, "clickCount": c }),
                &session,
            )
            .await?;
    }
    Ok(json!({ "ok": true, "tab_id": target_id, "px": px, "py": py, "button": btn, "clicks": click_count }))
}

/// Dispatch CDP `mouseWheel` at CSS viewport coordinates.
#[tauri::command]
pub async fn browser_mouse_scroll(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    x: f64,
    y: f64,
    delta_y: f64,
    normalized: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let (vw, vh) = read_viewport(&runtime, &session).await?;
    let (px, py) = if normalized.unwrap_or(true) {
        norm_to_css_px(x, y, vw, vh)
    } else {
        (x.clamp(0.0, vw), y.clamp(0.0, vh))
    };
    move_cursor_and_optional_ripple(&runtime, &session, px, py, false).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseWheel", "x": px, "y": py, "deltaX": 0.0, "deltaY": delta_y }),
            &session,
        )
        .await?;
    Ok(json!({ "ok": true, "tab_id": target_id, "px": px, "py": py, "delta_y": delta_y }))
}

/// Insert text via CDP `Input.insertText` into the currently focused element.
#[tauri::command]
pub async fn browser_type_text(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    text: String,
    submit: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::INSERT_TEXT,
            json!({ "text": text }),
            &session,
        )
        .await?;
    if submit.unwrap_or(false) {
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_KEY_EVENT,
                json!({ "type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13 }),
                &session,
            )
            .await?;
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_KEY_EVENT,
                json!({ "type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13 }),
                &session,
            )
            .await?;
    }
    Ok(json!({ "ok": true, "tab_id": target_id, "submitted": submit.unwrap_or(false) }))
}

/// Press a keyboard key or modifier chord (e.g. `"Enter"`, `"Control+a"`, `"Ctrl+Shift+T"`)
/// via CDP `Input.dispatchKeyEvent`.
#[tauri::command]
pub async fn browser_press_key(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    key: String,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let chord = parse_chord(&key);

    // Hold modifier keys down first.
    let mut held_mask = 0i64;
    for mod_key in &chord.modifier_keys {
        let (mvk, mcode) = key_virtual_code(mod_key);
        let bit = match *mod_key {
            "Alt" => 1,
            "Control" => 2,
            "Meta" => 4,
            "Shift" => 8,
            _ => 0,
        };
        held_mask |= bit;
        let mut ev = json!({ "type": "keyDown", "key": mod_key, "modifiers": held_mask });
        if mvk > 0 {
            ev["windowsVirtualKeyCode"] = json!(mvk);
        }
        if !mcode.is_empty() {
            ev["code"] = json!(mcode);
        }
        runtime
            .cdp
            .send_session(crate::browser::cdp::input::DISPATCH_KEY_EVENT, ev, &session)
            .await?;
    }

    let (vk, code) = key_virtual_code(&chord.key);
    let mut down = json!({ "type": "keyDown", "key": chord.key, "modifiers": chord.modifiers });
    let mut up = json!({ "type": "keyUp", "key": chord.key, "modifiers": chord.modifiers });
    if vk > 0 {
        down["windowsVirtualKeyCode"] = json!(vk);
        up["windowsVirtualKeyCode"] = json!(vk);
    }
    if !code.is_empty() {
        down["code"] = json!(code);
        up["code"] = json!(code);
    }
    if chord.modifiers == 0 && chord.key.chars().count() == 1 {
        down["text"] = json!(chord.key);
    }
    runtime
        .cdp
        .send_session(crate::browser::cdp::input::DISPATCH_KEY_EVENT, down, &session)
        .await?;
    runtime
        .cdp
        .send_session(crate::browser::cdp::input::DISPATCH_KEY_EVENT, up, &session)
        .await?;

    // Release modifier keys in reverse order.
    for mod_key in chord.modifier_keys.iter().rev() {
        let (mvk, mcode) = key_virtual_code(mod_key);
        let bit = match *mod_key {
            "Alt" => 1,
            "Control" => 2,
            "Meta" => 4,
            "Shift" => 8,
            _ => 0,
        };
        held_mask &= !bit;
        let mut ev = json!({ "type": "keyUp", "key": mod_key, "modifiers": held_mask });
        if mvk > 0 {
            ev["windowsVirtualKeyCode"] = json!(mvk);
        }
        if !mcode.is_empty() {
            ev["code"] = json!(mcode);
        }
        let _ = runtime
            .cdp
            .send_session(crate::browser::cdp::input::DISPATCH_KEY_EVENT, ev, &session)
            .await;
    }

    Ok(json!({ "ok": true, "tab_id": target_id, "key": key, "modifiers": chord.modifiers }))
}

/// Drag from `(x, y)` to `(x2, y2)` using the blue virtual cursor and CDP mouse events.
#[tauri::command]
pub async fn browser_mouse_drag(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    x: f64,
    y: f64,
    x2: f64,
    y2: f64,
    steps: Option<usize>,
    normalized: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let (vw, vh) = read_viewport(&runtime, &session).await?;
    let use_norm = normalized.unwrap_or(true);
    let (sx, sy) = if use_norm {
        norm_to_css_px(x, y, vw, vh)
    } else {
        (x.clamp(0.0, vw), y.clamp(0.0, vh))
    };
    let (ex, ey) = if use_norm {
        norm_to_css_px(x2, y2, vw, vh)
    } else {
        (x2.clamp(0.0, vw), y2.clamp(0.0, vh))
    };

    let pts = interpolate_drag_points(sx, sy, ex, ey, steps.unwrap_or(10));
    move_cursor_and_optional_ripple(&runtime, &session, sx, sy, true).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": sx, "y": sy }),
            &session,
        )
        .await?;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mousePressed", "x": sx, "y": sy, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await?;
    for (px, py) in &pts {
        move_cursor_and_optional_ripple(&runtime, &session, *px, *py, false).await;
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
                json!({ "type": "mouseMoved", "x": px, "y": py, "button": "left", "buttons": 1 }),
                &session,
            )
            .await?;
    }
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseReleased", "x": ex, "y": ey, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await?;

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "from": { "px": sx, "py": sy },
        "to": { "px": ex, "py": ey },
        "steps": pts.len(),
    }))
}

/// Scroll an `@eN` ref or CSS selector into the center of the viewport and return refreshed coords.
#[tauri::command]
pub async fn browser_scroll_to(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let trimmed = selector.trim();
    let css = crate::browser::selector::normalize(trimmed)?;
    let expr = format!(
        r#"(function(){{
            __HELPER__
            var found = __krythFind(__CSS__);
            if (found.invalid) return {{ ok: false, code: 'INVALID_SELECTOR', error: 'Invalid selector.' }};
            var el = found.el;
            if (!el || !el.isConnected) return {{ ok: false, code: 'ELEMENT_NOT_FOUND', error: 'Element not found.' }};
            try {{ el.scrollIntoView({{ behavior: 'instant', block: 'center', inline: 'center' }}); }} catch (e) {{ el.scrollIntoView(); }}
            var r = el.getBoundingClientRect();
            var vw = window.innerWidth || 1;
            var vh = window.innerHeight || 1;
            var px = Math.max(0, Math.min(vw, r.left + r.width / 2));
            var py = Math.max(0, Math.min(vh, r.top + r.height / 2));
            return {{
                ok: true,
                px: px,
                py: py,
                x_norm: Math.max(0, Math.min(1000, Math.round((px / vw) * 1000))),
                y_norm: Math.max(0, Math.min(1000, Math.round((py / vh) * 1000))),
                scroll_x: Math.round(window.scrollX || 0),
                scroll_y: Math.round(window.scrollY || 0),
                tag: (el.tagName || '').toLowerCase()
            }};
        }})()"#,
    )
    .replace("__HELPER__", crate::browser::selector::JS_RESOLVE_HELPER)
    .replace("__CSS__", &serde_json::to_string(&css).unwrap_or_default());

    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true }),
            &session,
        )
        .await?;
    let val = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    let mut obj = val.as_object().cloned().unwrap_or_default();
    obj.insert("tab_id".to_string(), json!(target_id));
    obj.insert("selector".to_string(), json!(trimmed));
    Ok(Value::Object(obj))
}

/// Wait until page resources and DOM mutations have been quiet for `idle_ms` (bounded by `timeout_ms`).
#[tauri::command]
pub async fn browser_wait_network_idle(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    idle_ms: Option<i64>,
    timeout_ms: Option<i64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let idle = idle_ms.unwrap_or(500).clamp(100, 10_000);
    let timeout = timeout_ms.unwrap_or(10_000).clamp(500, 30_000);

    let expr = format!(
        r#"(function(){{
            var idleMs = {idle};
            var timeoutMs = {timeout};
            var started = Date.now();
            var lastChange = Date.now();
            var lastCount = (performance.getEntriesByType && performance.getEntriesByType('resource').length) || 0;
            return new Promise(function(resolve){{
                var done = false;
                var observer = null;
                var timer = null;
                var maxTimer = null;
                function finish(settled){{
                    if (done) return;
                    done = true;
                    if (observer) {{ try {{ observer.disconnect(); }} catch(e) {{}} }}
                    if (timer) clearInterval(timer);
                    if (maxTimer) clearTimeout(maxTimer);
                    resolve({{
                        ok: true,
                        settled: settled,
                        elapsed_ms: Date.now() - started,
                        ready_state: document.readyState || '',
                        resource_count: lastCount,
                        url: location.href || ''
                    }});
                }}
                try {{
                    observer = new MutationObserver(function(){{ lastChange = Date.now(); }});
                    observer.observe(document.documentElement || document.body || document, {{
                        subtree: true, childList: true, attributes: false
                    }});
                }} catch(e) {{}}
                timer = setInterval(function(){{
                    var count = (performance.getEntriesByType && performance.getEntriesByType('resource').length) || 0;
                    if (count !== lastCount) {{
                        lastCount = count;
                        lastChange = Date.now();
                    }}
                    if (document.readyState === 'complete' && (Date.now() - lastChange) >= idleMs) {{
                        finish(true);
                    }}
                }}, 100);
                maxTimer = setTimeout(function(){{ finish(false); }}, timeoutMs);
            }});
        }})()"#
    );

    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true, "awaitPromise": true }),
            &session,
        )
        .await?;
    let val = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    let mut obj = val.as_object().cloned().unwrap_or_default();
    obj.entry("ok".to_string()).or_insert_with(|| json!(true));
    obj.insert("tab_id".to_string(), json!(target_id));
    Ok(Value::Object(obj))
}

/// Probe DOM accessibility on the current page: checks live extractor element count,
/// cross-origin iframes, canvas-heavy regions, CDP `DOMSnapshot.captureSnapshot`
/// pierced node count (catches closed shadow roots where supported), and CDP
/// `Accessibility.getFullAXTree` node count. Recommends `"dom"`, `"ax_tree"`, or `"vision_som"`.
#[tauri::command]
pub async fn browser_probe_dom(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;

    let mut dom_elements = 0usize;
    let mut cross_origin_iframes = 0usize;
    let mut canvas_count = 0usize;
    let mut url = String::new();
    let mut dom_error: Option<String> = None;

    match ensure_extractor(&runtime, &session).await {
        Ok(()) => {
            let probe_js = r#"(function(){
                var snap = window.__krythElements ? window.__krythElements.extract() : { elements: [], frames: [], url: location.href || '' };
                var xo = 0;
                for (var i = 0; i < (snap.frames || []).length; i++) {
                    if (snap.frames[i] && snap.frames[i].needs_vision) xo++;
                }
                var canvases = 0;
                try { canvases = document.querySelectorAll('canvas').length; } catch(e) {}
                return {
                    url: snap.url || location.href || '',
                    element_count: (snap.elements || []).length,
                    cross_origin_iframes: xo,
                    canvas_count: canvases
                };
            })()"#;
            match runtime
                .cdp
                .send_session(
                    crate::browser::cdp::runtime::EVALUATE,
                    json!({ "expression": probe_js, "returnByValue": true }),
                    &session,
                )
                .await
            {
                Ok(res) => {
                    let v = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
                    url = v.get("url").and_then(|s| s.as_str()).unwrap_or("").to_string();
                    dom_elements = v.get("element_count").and_then(|n| n.as_u64()).unwrap_or(0) as usize;
                    cross_origin_iframes = v.get("cross_origin_iframes").and_then(|n| n.as_u64()).unwrap_or(0) as usize;
                    canvas_count = v.get("canvas_count").and_then(|n| n.as_u64()).unwrap_or(0) as usize;
                }
                Err(err) => dom_error = Some(err),
            }
        }
        Err(err) => dom_error = Some(err),
    }

    // Attempt CDP DOMSnapshot.captureSnapshot (pierces closed shadow roots when supported).
    let mut snapshot_docs = 0usize;
    let mut snapshot_supported = false;
    if let Ok(ds) = runtime
        .cdp
        .send_session(
            crate::browser::cdp::dom_snapshot::CAPTURE_SNAPSHOT,
            json!({ "computedStyles": [], "includeDOMRects": false }),
            &session,
        )
        .await
    {
        if let Some(docs) = ds.get("documents").and_then(|d| d.as_array()) {
            snapshot_supported = true;
            snapshot_docs = docs.len();
        }
    }

    // Attempt CDP Accessibility.getFullAXTree as a second fallback.
    let mut ax_nodes = 0usize;
    let _ = runtime
        .cdp
        .send_session(crate::browser::cdp::accessibility::ENABLE, json!({}), &session)
        .await;
    if let Ok(ax) = runtime
        .cdp
        .send_session(crate::browser::cdp::accessibility::GET_FULL_AX_TREE, json!({}), &session)
        .await
    {
        if let Some(nodes) = ax.get("nodes").and_then(|n| n.as_array()) {
            ax_nodes = nodes.len();
        }
    }

    let (recommended_mode, reason) = if dom_error.is_some() || (dom_elements == 0 && (canvas_count > 0 || cross_origin_iframes > 0)) {
        (
            "vision_som",
            "Interactive DOM is blocked, empty, or covered by canvas/cross-origin iframes. Use screenshot(with_som=True) + mouse_click.",
        )
    } else if dom_elements == 0 && ax_nodes > 10 {
        (
            "ax_tree",
            "Standard DOM extractor found 0 elements, but CDP Accessibility tree has nodes (possible closed shadow DOM). Try get_accessibility_tree or screenshot(with_som=True).",
        )
    } else if cross_origin_iframes > 0 {
        (
            "hybrid",
            "Page has both accessible DOM elements and cross-origin iframes. Use click_ref for normal controls and screenshot(with_som=True) for iframe content.",
        )
    } else if dom_elements == 0 {
        (
            "vision_som",
            "No interactive DOM elements detected in the current viewport. Try wait_network_idle, scroll, or screenshot(with_som=True).",
        )
    } else {
        (
            "dom",
            "DOM extractor is healthy. Prefer snapshot/get_elements -> click_ref for speed and reliability.",
        )
    };

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "url": url,
        "recommended_mode": recommended_mode,
        "reason": reason,
        "dom_elements": dom_elements,
        "cross_origin_iframes": cross_origin_iframes,
        "canvas_count": canvas_count,
        "ax_nodes": ax_nodes,
        "dom_snapshot_supported": snapshot_supported,
        "dom_snapshot_docs": snapshot_docs,
        "dom_error": dom_error,
    }))
}

/// Hover a live `@eN` reference from `window.__krythElements` with virtual cursor movement.
#[tauri::command]
pub async fn browser_hover_ref(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    ref_id: String,
    expected_gen: Option<u64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    ensure_extractor(&runtime, &session).await?;

    let gen_arg = match expected_gen {
        Some(g) => g.to_string(),
        None => "null".to_string(),
    };
    let ref_json = serde_json::to_string(ref_id.trim()).unwrap_or_else(|_| "\"\"".to_string());
    let resolve_expr = format!("window.__krythElements.resolve({ref_json}, {gen_arg})");
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": resolve_expr, "returnByValue": true }),
            &session,
        )
        .await?;
    let info = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    if info.get("ok").and_then(|v| v.as_bool()) != Some(true) {
        return Ok(json!({
            "ok": false,
            "tab_id": target_id,
            "ref_id": ref_id,
            "code": info.get("code").and_then(|v| v.as_str()).unwrap_or("STALE_ELEMENT_REFERENCE"),
            "error": info.get("error").and_then(|v| v.as_str()).unwrap_or("Element reference is stale or invalid."),
        }));
    }

    let px = info.get("px").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let py = info.get("py").and_then(|v| v.as_f64()).unwrap_or(0.0);
    move_cursor_and_optional_ripple(&runtime, &session, px, py, false).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": px, "y": py }),
            &session,
        )
        .await?;

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "ref_id": ref_id,
        "tag": info.get("tag"),
        "label": info.get("label"),
        "px": px,
        "py": py,
        "generation": info.get("generation"),
    }))
}

/// Double-click a live `@eN` reference with virtual cursor ripple and CDP `clickCount: 1, 2`.
#[tauri::command]
pub async fn browser_double_click_ref(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    ref_id: String,
    expected_gen: Option<u64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    ensure_extractor(&runtime, &session).await?;

    let gen_arg = match expected_gen {
        Some(g) => g.to_string(),
        None => "null".to_string(),
    };
    let ref_json = serde_json::to_string(ref_id.trim()).unwrap_or_else(|_| "\"\"".to_string());
    let resolve_expr = format!("window.__krythElements.resolve({ref_json}, {gen_arg})");
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": resolve_expr, "returnByValue": true }),
            &session,
        )
        .await?;
    let info = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    if info.get("ok").and_then(|v| v.as_bool()) != Some(true) {
        return Ok(json!({
            "ok": false,
            "tab_id": target_id,
            "ref_id": ref_id,
            "code": info.get("code").and_then(|v| v.as_str()).unwrap_or("STALE_ELEMENT_REFERENCE"),
            "error": info.get("error").and_then(|v| v.as_str()).unwrap_or("Element reference is stale or invalid."),
        }));
    }

    let px = info.get("px").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let py = info.get("py").and_then(|v| v.as_f64()).unwrap_or(0.0);
    move_cursor_and_optional_ripple(&runtime, &session, px, py, true).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": px, "y": py }),
            &session,
        )
        .await?;
    for c in [1i64, 2] {
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
                json!({ "type": "mousePressed", "x": px, "y": py, "button": "left", "clickCount": c }),
                &session,
            )
            .await?;
        runtime
            .cdp
            .send_session(
                crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
                json!({ "type": "mouseReleased", "x": px, "y": py, "button": "left", "clickCount": c }),
                &session,
            )
            .await?;
    }

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "ref_id": ref_id,
        "tag": info.get("tag"),
        "label": info.get("label"),
        "px": px,
        "py": py,
        "generation": info.get("generation"),
    }))
}

/// Accept or dismiss a blocking JavaScript `alert()` / `confirm()` / `prompt()` dialog
/// via CDP `Page.handleJavaScriptDialog`.
#[tauri::command]
pub async fn browser_handle_dialog(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    accept: bool,
    prompt_text: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let mut params = json!({ "accept": accept });
    if let Some(txt) = prompt_text {
        params["promptText"] = json!(txt);
    }
    match runtime
        .cdp
        .send_session(
            crate::browser::cdp::page::HANDLE_JAVASCRIPT_DIALOG,
            params,
            &session,
        )
        .await
    {
        Ok(_) => Ok(json!({ "ok": true, "tab_id": target_id, "accept": accept })),
        Err(err) => Ok(json!({
            "ok": false,
            "tab_id": target_id,
            "code": "NO_DIALOG_OPEN",
            "error": err,
        })),
    }
}

/// Return a compact list of interactive Accessibility tree nodes (including nodes inside
/// closed Shadow DOM where WebView2 exposes `backendDOMNodeId`).
#[tauri::command]
pub async fn browser_get_ax_elements(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let _ = runtime
        .cdp
        .send_session(crate::browser::cdp::accessibility::ENABLE, json!({}), &session)
        .await;
    let res = runtime
        .cdp
        .send_session(crate::browser::cdp::accessibility::GET_FULL_AX_TREE, json!({}), &session)
        .await?;
    let nodes = res.get("nodes").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let mut out = Vec::new();
    for node in nodes {
        if node.get("ignored").and_then(|v| v.as_bool()) == Some(true) {
            continue;
        }
        let role = node
            .get("role")
            .and_then(|r| r.get("value"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        if !is_interactive_ax_role(role) {
            continue;
        }
        let Some(backend_id) = node.get("backendDOMNodeId").and_then(|v| v.as_i64()) else {
            continue;
        };
        let name = node
            .get("name")
            .and_then(|n| n.get("value"))
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .chars()
            .take(120)
            .collect::<String>();
        out.push(json!({
            "backend_node_id": backend_id,
            "role": role,
            "name": name,
        }));
        if out.len() >= 150 {
            break;
        }
    }
    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "count": out.len(),
        "elements": out,
    }))
}

/// Click an Accessibility / closed-Shadow-DOM node directly by its CDP `backendDOMNodeId`
/// using `DOM.getBoxModel`, moving the blue virtual cursor + ripple before CDP click.
#[tauri::command]
pub async fn browser_click_ax_node(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    backend_node_id: i64,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;

    let bm = match runtime
        .cdp
        .send_session(
            crate::browser::cdp::dom::GET_BOX_MODEL,
            json!({ "backendNodeId": backend_node_id }),
            &session,
        )
        .await
    {
        Ok(val) => val,
        Err(err) => {
            return Ok(json!({
                "ok": false,
                "tab_id": target_id,
                "backend_node_id": backend_node_id,
                "code": "AX_NODE_NO_BOX_MODEL",
                "error": format!("Could not resolve box model for backendNodeId {backend_node_id}: {err}"),
            }));
        }
    };
    let content = match bm
        .get("model")
        .and_then(|m| m.get("content"))
        .and_then(|v| v.as_array())
    {
        Some(arr) if arr.len() >= 8 => arr,
        _ => {
            return Ok(json!({
                "ok": false,
                "tab_id": target_id,
                "backend_node_id": backend_node_id,
                "code": "AX_NODE_NO_BOX_MODEL",
                "error": "DOM.getBoxModel returned invalid quad coordinates.",
            }));
        }
    };
    let px = (content[0].as_f64().unwrap_or(0.0) + content[2].as_f64().unwrap_or(0.0)) / 2.0;
    let py = (content[1].as_f64().unwrap_or(0.0) + content[5].as_f64().unwrap_or(0.0)) / 2.0;

    move_cursor_and_optional_ripple(&runtime, &session, px, py, true).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": px, "y": py }),
            &session,
        )
        .await?;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mousePressed", "x": px, "y": py, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await?;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseReleased", "x": px, "y": py, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await?;

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "backend_node_id": backend_node_id,
        "px": px,
        "py": py,
    }))
}

/// Recursively flatten a CDP `Page.getFrameTree` response into structured frame records.
/// Compares each child frame's `securityOrigin` to the main frame's `securityOrigin`
/// to identify cross-origin iframes cleanly.
pub fn flatten_frame_tree(tree: &Value) -> Vec<Value> {
    let main_origin = tree
        .get("frame")
        .and_then(|f| f.get("securityOrigin"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    let mut out = Vec::new();
    fn walk(node: &Value, parent_id: Option<&str>, main_origin: &str, depth: usize, out: &mut Vec<Value>) {
        if depth > 12 {
            return;
        }
        if let Some(frame) = node.get("frame") {
            let id = frame.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let url = frame.get("url").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let origin = frame.get("securityOrigin").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let is_main = parent_id.is_none();
            let is_cross_origin = !is_main && (origin.is_empty() || origin == "null" || origin != main_origin);
            out.push(json!({
                "frame_id": id,
                "parent_id": parent_id,
                "url": url,
                "origin": origin,
                "is_main": is_main,
                "is_cross_origin": is_cross_origin,
                "depth": depth,
            }));
            if let Some(children) = node.get("childFrames").and_then(|v| v.as_array()) {
                for child in children {
                    walk(child, Some(&id), main_origin, depth + 1, out);
                }
            }
        }
    }
    walk(tree, None, &main_origin, 0, &mut out);
    out
}

/// Convert iframe-local CSS px coordinates to top-level CSS px + normalized 0..1000 coords.
pub fn offset_frame_coords(
    local_px: f64,
    local_py: f64,
    frame_x: f64,
    frame_y: f64,
    top_vw: f64,
    top_vh: f64,
) -> (f64, f64, i64, i64) {
    let vw = top_vw.max(1.0);
    let vh = top_vh.max(1.0);
    let px = (frame_x + local_px).clamp(0.0, vw);
    let py = (frame_y + local_py).clamp(0.0, vh);
    let x_norm = ((px / vw) * 1000.0).round().clamp(0.0, 1000.0) as i64;
    let y_norm = ((py / vh) * 1000.0).round().clamp(0.0, 1000.0) as i64;
    (px, py, x_norm, y_norm)
}

/// Resolve an iframe's top-level viewport bounding rect via `DOM.getFrameOwner` + `DOM.getBoxModel`.
pub(crate) async fn get_frame_viewport_rect(
    cdp: &crate::browser::cdp::CdpConnection,
    session: &str,
    frame_id: &str,
) -> Result<(f64, f64, f64, f64), String> {
    let owner = cdp
        .send_session(
            crate::browser::cdp::dom::GET_FRAME_OWNER,
            json!({ "frameId": frame_id }),
            session,
        )
        .await?;
    let backend_node_id = owner
        .get("backendNodeId")
        .and_then(|v| v.as_i64())
        .ok_or_else(|| format!("DOM.getFrameOwner returned no backendNodeId for frame {frame_id}"))?;
    let bm = cdp
        .send_session(
            crate::browser::cdp::dom::GET_BOX_MODEL,
            json!({ "backendNodeId": backend_node_id }),
            session,
        )
        .await?;
    let content = bm
        .get("model")
        .and_then(|m| m.get("content"))
        .and_then(|v| v.as_array())
        .filter(|arr| arr.len() >= 8)
        .ok_or_else(|| format!("DOM.getBoxModel returned invalid quad for frame {frame_id}"))?;
    let x = content[0].as_f64().unwrap_or(0.0);
    let y = content[1].as_f64().unwrap_or(0.0);
    let w = (content[2].as_f64().unwrap_or(x) - x).max(0.0);
    let h = (content[5].as_f64().unwrap_or(y) - y).max(0.0);
    Ok((x, y, w, h))
}

/// Core testable implementation for listing all frames (including cross-origin iframes).
pub(crate) async fn list_frames_inner(
    cdp: &crate::browser::cdp::CdpConnection,
    session: &str,
    target_id: &str,
) -> Result<Value, String> {
    let res = cdp
        .send_session(crate::browser::cdp::page::GET_FRAME_TREE, json!({}), session)
        .await?;
    let tree = res.get("frameTree").cloned().unwrap_or(json!({}));
    let frames = flatten_frame_tree(&tree);
    let cross_origin_count = frames
        .iter()
        .filter(|f| f.get("is_cross_origin").and_then(|v| v.as_bool()) == Some(true))
        .count();
    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "count": frames.len(),
        "cross_origin_count": cross_origin_count,
        "frames": frames,
    }))
}

/// Core testable implementation for extracting interactive elements inside a cross-origin iframe
/// using `Page.createIsolatedWorld` + `DOM_EXTRACTOR_SCRIPT` + `DOM.getFrameOwner` box offset.
pub(crate) async fn extract_frame_elements_inner(
    cdp: &crate::browser::cdp::CdpConnection,
    session: &str,
    target_id: &str,
    frame_id: &str,
) -> Result<Value, String> {
    let (fx, fy, fw, fh) = get_frame_viewport_rect(cdp, session, frame_id)
        .await
        .unwrap_or((0.0, 0.0, 1.0, 1.0));

    let vp_res = cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({
                "expression": "({ w: window.innerWidth || 1, h: window.innerHeight || 1 })",
                "returnByValue": true,
            }),
            session,
        )
        .await
        .ok();
    let vp_val = vp_res
        .as_ref()
        .and_then(|r| r.get("result"))
        .and_then(|r| r.get("value"));
    let top_vw = vp_val.and_then(|v| v.get("w")).and_then(|v| v.as_f64()).unwrap_or(1280.0);
    let top_vh = vp_val.and_then(|v| v.get("h")).and_then(|v| v.as_f64()).unwrap_or(800.0);

    let world = match cdp
        .send_session(
            crate::browser::cdp::page::CREATE_ISOLATED_WORLD,
            json!({
                "frameId": frame_id,
                "worldName": "__kryth_xo_world",
                "grantUniveralAccess": false,
            }),
            session,
        )
        .await
    {
        Ok(w) => w,
        Err(err) => {
            return Ok(json!({
                "ok": false,
                "tab_id": target_id,
                "frame_id": frame_id,
                "needs_vision": true,
                "frame_rect": { "x": fx, "y": fy, "width": fw, "height": fh },
                "code": "FRAME_ISOLATED_WORLD_FAILED",
                "error": format!("Cross-origin frame {frame_id} requires vision fallback (screenshot with_som=True): {err}"),
            }));
        }
    };

    let Some(context_id) = world.get("executionContextId").and_then(|v| v.as_i64()) else {
        return Ok(json!({
            "ok": false,
            "tab_id": target_id,
            "frame_id": frame_id,
            "needs_vision": true,
            "frame_rect": { "x": fx, "y": fy, "width": fw, "height": fh },
            "code": "FRAME_NO_EXECUTION_CONTEXT",
            "error": format!("No executionContextId returned for frame {frame_id}; use screenshot(with_som=True)."),
        }));
    };

    let inject_expr = format!(
        "(function(){{ if (!window.__krythElements || window.__krythElements.version !== 2) {{ {DOM_EXTRACTOR_SCRIPT}; }} return window.__krythElements.extract(); }})()"
    );
    let eval = cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({
                "expression": inject_expr,
                "contextId": context_id,
                "returnByValue": true,
            }),
            session,
        )
        .await?;
    let snap = eval.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    let frame_vw = snap.get("viewport").and_then(|v| v.get("width")).and_then(|v| v.as_f64()).unwrap_or(fw.max(1.0));
    let frame_vh = snap.get("viewport").and_then(|v| v.get("height")).and_then(|v| v.as_f64()).unwrap_or(fh.max(1.0));

    let mut mapped = Vec::new();
    if let Some(elems) = snap.get("elements").and_then(|v| v.as_array()) {
        for el in elems {
            let local_x = el.get("x_norm").and_then(|v| v.as_f64()).unwrap_or(0.0) / 1000.0 * frame_vw;
            let local_y = el.get("y_norm").and_then(|v| v.as_f64()).unwrap_or(0.0) / 1000.0 * frame_vh;
            let (px, py, x_norm, y_norm) = offset_frame_coords(local_x, local_y, fx, fy, top_vw, top_vh);
            let mut item = el.clone();
            if let Some(obj) = item.as_object_mut() {
                obj.insert("frame_id".to_string(), json!(frame_id));
                obj.insert("x_norm".to_string(), json!(x_norm));
                obj.insert("y_norm".to_string(), json!(y_norm));
                obj.insert("top_px".to_string(), json!(px));
                obj.insert("top_py".to_string(), json!(py));
            }
            mapped.push(item);
        }
    }

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "frame_id": frame_id,
        "context_id": context_id,
        "url": snap.get("url").cloned().unwrap_or(json!("")),
        "title": snap.get("title").cloned().unwrap_or(json!("")),
        "generation": snap.get("generation").cloned().unwrap_or(json!(0)),
        "frame_rect": { "x": fx, "y": fy, "width": fw, "height": fh },
        "count": mapped.len(),
        "elements": mapped,
    }))
}

/// Core testable implementation for clicking an `@eN` reference inside a cross-origin iframe.
pub(crate) async fn click_frame_ref_inner(
    cdp: &crate::browser::cdp::CdpConnection,
    session: &str,
    target_id: &str,
    frame_id: &str,
    ref_id: &str,
    expected_gen: Option<u64>,
) -> Result<Value, String> {
    let (fx, fy, _fw, _fh) = get_frame_viewport_rect(cdp, session, frame_id)
        .await
        .map_err(|e| format!("Could not resolve frame owner bounds for {frame_id}: {e}"))?;

    let world = cdp
        .send_session(
            crate::browser::cdp::page::CREATE_ISOLATED_WORLD,
            json!({
                "frameId": frame_id,
                "worldName": "__kryth_xo_world",
                "grantUniveralAccess": false,
            }),
            session,
        )
        .await?;
    let context_id = world
        .get("executionContextId")
        .and_then(|v| v.as_i64())
        .ok_or_else(|| format!("No executionContextId returned for frame {frame_id}"))?;

    let gen_arg = match expected_gen {
        Some(g) => g.to_string(),
        None => "null".to_string(),
    };
    let ref_json = serde_json::to_string(ref_id.trim()).unwrap_or_else(|_| "\"\"".to_string());
    let expr = format!(
        "(function(){{ if (!window.__krythElements) return {{ ok: false, code: 'FRAME_EXTRACTOR_MISSING', error: 'Run extract_frame_elements first.' }}; return window.__krythElements.resolve({ref_json}, {gen_arg}); }})()"
    );
    let res = cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "contextId": context_id, "returnByValue": true }),
            session,
        )
        .await?;
    let info = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    if info.get("ok").and_then(|v| v.as_bool()) != Some(true) {
        return Ok(json!({
            "ok": false,
            "tab_id": target_id,
            "frame_id": frame_id,
            "ref_id": ref_id,
            "code": info.get("code").and_then(|v| v.as_str()).unwrap_or("STALE_ELEMENT_REFERENCE"),
            "error": info.get("error").and_then(|v| v.as_str()).unwrap_or("Frame element reference is stale or invalid."),
        }));
    }

    let local_px = info.get("px").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let local_py = info.get("py").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let top_px = fx + local_px;
    let top_py = fy + local_py;

    cdp.send_session(
        crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
        json!({ "type": "mouseMoved", "x": top_px, "y": top_py }),
        session,
    )
    .await?;
    cdp.send_session(
        crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
        json!({ "type": "mousePressed", "x": top_px, "y": top_py, "button": "left", "clickCount": 1 }),
        session,
    )
    .await?;
    cdp.send_session(
        crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
        json!({ "type": "mouseReleased", "x": top_px, "y": top_py, "button": "left", "clickCount": 1 }),
        session,
    )
    .await?;

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "frame_id": frame_id,
        "ref_id": ref_id,
        "tag": info.get("tag"),
        "label": info.get("label"),
        "px": top_px,
        "py": top_py,
        "generation": info.get("generation"),
    }))
}

/// List all frames (main, same-origin, cross-origin) via CDP `Page.getFrameTree`.
#[tauri::command]
pub async fn browser_list_frames(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    list_frames_inner(&runtime.cdp, &session, &target_id).await
}

/// Extract interactive DOM elements inside a cross-origin iframe via an isolated world.
/// Coordinates are automatically translated to top-level viewport coordinates.
#[tauri::command]
pub async fn browser_extract_frame_elements(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    frame_id: String,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    extract_frame_elements_inner(&runtime.cdp, &session, &target_id, &frame_id).await
}

/// Click an `@eN` reference inside a cross-origin iframe, moving the blue virtual cursor
/// on the top-level document and dispatching CDP mouse events at offset coordinates.
#[tauri::command]
pub async fn browser_click_frame_ref(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    frame_id: String,
    ref_id: String,
    expected_gen: Option<u64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let res = click_frame_ref_inner(&runtime.cdp, &session, &target_id, &frame_id, &ref_id, expected_gen).await?;
    if res.get("ok").and_then(|v| v.as_bool()) == Some(true) {
        let px = res.get("px").and_then(|v| v.as_f64()).unwrap_or(0.0);
        let py = res.get("py").and_then(|v| v.as_f64()).unwrap_or(0.0);
        move_cursor_and_optional_ripple(&runtime, &session, px, py, true).await;
    }
    Ok(res)
}

/// Get all cookies for the current page (or all if `urls` is empty).
#[tauri::command]
pub async fn browser_get_cookies(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    urls: Option<Vec<String>>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let mut params = json!({});
    if let Some(urls) = urls {
        if !urls.is_empty() {
            params["urls"] = json!(urls);
        }
    }
    let res = runtime
        .cdp
        .send_session(crate::browser::cdp::network::GET_COOKIES, params, &session)
        .await?;
    let cookies = res.get("cookies").cloned().unwrap_or(json!([]));
    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "cookies": cookies,
    }))
}

/// Set cookies for the current page.
#[tauri::command]
pub async fn browser_set_cookies(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    cookies: Vec<Value>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::network::SET_COOKIES,
            json!({ "cookies": cookies }),
            &session,
        )
        .await?;
    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "result": res,
    }))
}

/// Delete specific cookies.
#[tauri::command]
pub async fn browser_delete_cookies(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    name: String,
    url: String,
    domain: Option<String>,
    path: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let mut params = json!({ "name": name, "url": url });
    if let Some(d) = domain { params["domain"] = json!(d); }
    if let Some(p) = path { params["path"] = json!(p); }
    let _ = runtime
        .cdp
        .send_session(crate::browser::cdp::network::DELETE_COOKIES, params, &session)
        .await?;
    Ok(json!({ "ok": true, "tab_id": target_id }))
}

/// Get all DOM storage (localStorage/sessionStorage) items for a given origin.
#[tauri::command]
pub async fn browser_get_storage(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    origin: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let mut params = json!({});
    if let Some(origin) = origin {
        params["origin"] = json!(origin);
    }
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::storage::GET_DOM_STORAGE_ITEMS,
            params,
            &session,
        )
        .await?;
    let items = res.get("items").cloned().unwrap_or(json!([]));
    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "items": items,
    }))
}

/// Set a DOM storage item (localStorage or sessionStorage).
#[tauri::command]
pub async fn browser_set_storage(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    origin: String,
    key: String,
    value: String,
    is_session: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::storage::SET_DOM_STORAGE_ITEM,
            json!({
                "origin": origin,
                "key": key,
                "value": value,
                "isSession": is_session.unwrap_or(false),
            }),
            &session,
        )
        .await?;
    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "result": res,
    }))
}

/// Remove a DOM storage item.
#[tauri::command]
pub async fn browser_remove_storage(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    origin: String,
    key: String,
    is_session: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let _ = runtime
        .cdp
        .send_session(
            crate::browser::cdp::storage::REMOVE_DOM_STORAGE_ITEM,
            json!({
                "origin": origin,
                "key": key,
                "isSession": is_session.unwrap_or(false),
            }),
            &session,
        )
        .await?;
    Ok(json!({ "ok": true, "tab_id": target_id }))
}

/// Click a live `@eN` reference from `window.__krythElements`.
/// Validates registry generation and live bounding rect before clicking.
/// Never silently clicks a stale or different element.
#[tauri::command]
pub async fn browser_click_ref(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    ref_id: String,
    expected_gen: Option<u64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    ensure_agent_owns_interaction(&runtime)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    ensure_extractor(&runtime, &session).await?;

    let gen_arg = match expected_gen {
        Some(g) => g.to_string(),
        None => "null".to_string(),
    };
    let ref_json = serde_json::to_string(ref_id.trim()).unwrap_or_else(|_| "\"\"".to_string());
    let resolve_expr = format!("window.__krythElements.resolve({ref_json}, {gen_arg})");
    let res = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": resolve_expr, "returnByValue": true }),
            &session,
        )
        .await?;
    let info = res.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(json!({}));
    if info.get("ok").and_then(|v| v.as_bool()) != Some(true) {
        return Ok(json!({
            "ok": false,
            "tab_id": target_id,
            "ref_id": ref_id,
            "code": info.get("code").and_then(|v| v.as_str()).unwrap_or("STALE_ELEMENT_REFERENCE"),
            "error": info.get("error").and_then(|v| v.as_str()).unwrap_or("Element reference is stale or invalid."),
        }));
    }

    let px = info.get("px").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let py = info.get("py").and_then(|v| v.as_f64()).unwrap_or(0.0);
    move_cursor_and_optional_ripple(&runtime, &session, px, py, true).await;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseMoved", "x": px, "y": py }),
            &session,
        )
        .await?;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mousePressed", "x": px, "y": py, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await?;
    runtime
        .cdp
        .send_session(
            crate::browser::cdp::input::DISPATCH_MOUSE_EVENT,
            json!({ "type": "mouseReleased", "x": px, "y": py, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await?;

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "ref_id": ref_id,
        "tag": info.get("tag"),
        "label": info.get("label"),
        "px": px,
        "py": py,
        "x_norm": info.get("x_norm"),
        "y_norm": info.get("y_norm"),
        "generation": info.get("generation"),
    }))
}

/// Capture a JPEG (quality 75, `fromSurface: true`) screenshot with optional
/// temporary Set-of-Mark numbered badges.
/// Guarantees `#__kryth_som_layer` removal even if capture fails or times out.
#[tauri::command]
pub async fn browser_screenshot_som(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    with_som: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;

    let use_som = with_som.unwrap_or(true);
    let mut som_injected = false;
    let mut som_warning: Option<String> = None;
    let mut mapping = json!({});
    let mut snapshot = json!({});

    if use_som {
        let _ = ensure_extractor(&runtime, &session).await;
        match runtime
            .cdp
            .send_session(
                crate::browser::cdp::runtime::EVALUATE,
                json!({ "expression": SOM_SHOW_SCRIPT, "returnByValue": true }),
                &session,
            )
            .await
        {
            Ok(res) => {
                if let Some(ex) = res.get("exceptionDetails") {
                    som_warning = Some(format!(
                        "SoM overlay blocked (CSP/Trusted Types): {}",
                        ex.get("text").and_then(|v| v.as_str()).unwrap_or("unknown error")
                    ));
                } else if let Some(val) = res.get("result").and_then(|r| r.get("value")) {
                    if val.get("ok").and_then(|v| v.as_bool()) == Some(true) {
                        som_injected = true;
                        mapping = val.get("mapping").cloned().unwrap_or(json!({}));
                        snapshot = val.get("snapshot").cloned().unwrap_or(json!({}));
                    } else {
                        som_warning = Some(
                            val.get("error")
                                .and_then(|v| v.as_str())
                                .unwrap_or("SoM overlay could not be rendered")
                                .to_string(),
                        );
                    }
                }
            }
            Err(err) => {
                som_warning = Some(format!("SoM overlay injection failed: {err}"));
            }
        }
    }

    // Calculate viewport scale so width is bounded to 1280px when possible.
    let (vw, vh) = read_viewport(&runtime, &session).await.unwrap_or((1280.0, 800.0));
    let scale = if vw > 1280.0 { 1280.0 / vw } else { 1.0 };

    let capture_result = runtime
        .cdp
        .send_session(
            crate::browser::cdp::page::CAPTURE_SCREENSHOT,
            json!({
                "format": "jpeg",
                "quality": 75,
                "fromSurface": true,
                "clip": { "x": 0, "y": 0, "width": vw, "height": vh, "scale": scale }
            }),
            &session,
        )
        .await;

    // Guaranteed cleanup even if capture failed or timed out.
    if som_injected {
        let _ = runtime
            .cdp
            .send_session(
                crate::browser::cdp::runtime::EVALUATE,
                json!({ "expression": SOM_HIDE_SCRIPT, "returnByValue": true }),
                &session,
            )
            .await;
    }

    let shot = capture_result?;
    let data = shot.get("data").and_then(|v| v.as_str()).unwrap_or("").to_string();

    Ok(json!({
        "ok": true,
        "tab_id": target_id,
        "format": "jpeg",
        "quality": 75,
        "screenshot": data,
        "with_som": som_injected,
        "som_warning": som_warning,
        "mapping": mapping,
        "viewport": { "width": vw, "height": vh, "scale": scale },
        "generation": snapshot.get("generation"),
        "state_id": snapshot.get("state_id"),
        "url": snapshot.get("url"),
        "title": snapshot.get("title"),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn norm_to_css_px_clamps_and_scales() {
        assert_eq!(norm_to_css_px(500.0, 500.0, 1280.0, 800.0), (640.0, 400.0));
        assert_eq!(norm_to_css_px(-20.0, 1500.0, 1000.0, 500.0), (0.0, 500.0));
        assert_eq!(norm_to_css_px(0.0, 1000.0, 800.0, 600.0), (0.0, 600.0));
    }

    #[test]
    fn injected_scripts_contain_no_inner_or_outer_html() {
        for (name, script) in [
            ("DOM_EXTRACTOR_SCRIPT", DOM_EXTRACTOR_SCRIPT),
            ("VIRTUAL_CURSOR_SCRIPT", VIRTUAL_CURSOR_SCRIPT),
            ("SOM_SHOW_SCRIPT", SOM_SHOW_SCRIPT),
            ("SOM_HIDE_SCRIPT", SOM_HIDE_SCRIPT),
        ] {
            assert!(
                !script.contains("innerHTML"),
                "{name} must not use innerHTML (Trusted Types safety)"
            );
            assert!(
                !script.contains("outerHTML"),
                "{name} must not use outerHTML (Trusted Types safety)"
            );
        }
    }

    #[test]
    fn som_cleanup_script_targets_overlay_id() {
        assert!(SOM_SHOW_SCRIPT.contains("__kryth_som_layer"));
        assert!(SOM_HIDE_SCRIPT.contains("__kryth_som_layer"));
        assert!(SOM_HIDE_SCRIPT.contains(".remove()"));
    }

    #[test]
    fn virtual_cursor_uses_blue_svg_and_pointer_events_none() {
        assert!(VIRTUAL_CURSOR_SCRIPT.contains("__kryth_virtual_cursor"));
        assert!(VIRTUAL_CURSOR_SCRIPT.contains("#165DFF"));
        assert!(VIRTUAL_CURSOR_SCRIPT.contains("pointerEvents = 'none'"));
        assert!(VIRTUAL_CURSOR_SCRIPT.contains("createElementNS"));
    }

    #[test]
    fn key_virtual_code_maps_common_keys() {
        assert_eq!(key_virtual_code("Enter"), (13, "Enter".to_string()));
        assert_eq!(key_virtual_code("Escape"), (27, "Escape".to_string()));
        assert_eq!(key_virtual_code("Tab"), (9, "Tab".to_string()));
        assert_eq!(key_virtual_code("ArrowDown"), (40, "ArrowDown".to_string()));
        assert_eq!(key_virtual_code("a"), (65, "KeyA".to_string()));
        assert_eq!(key_virtual_code("5"), (53, "Digit5".to_string()));
        assert_eq!(key_virtual_code("F5"), (116, "F5".to_string()));
    }

    #[test]
    fn parse_chord_handles_modifiers_and_single_keys() {
        let single = parse_chord("Enter");
        assert_eq!(single.modifiers, 0);
        assert!(single.modifier_keys.is_empty());
        assert_eq!(single.key, "Enter");

        let copy = parse_chord("Control+c");
        assert_eq!(copy.modifiers, 2);
        assert_eq!(copy.modifier_keys, vec!["Control"]);
        assert_eq!(copy.key, "c");

        let reopen = parse_chord("Ctrl+Shift+T");
        assert_eq!(reopen.modifiers, 2 | 8);
        assert_eq!(reopen.modifier_keys, vec!["Control", "Shift"]);
        assert_eq!(reopen.key, "T");

        let back = parse_chord("Alt+ArrowLeft");
        assert_eq!(back.modifiers, 1);
        assert_eq!(back.modifier_keys, vec!["Alt"]);
        assert_eq!(back.key, "ArrowLeft");
    }

    #[test]
    fn interpolate_drag_points_uses_ease_in_out_and_reaches_destination() {
        let pts = interpolate_drag_points(0.0, 0.0, 100.0, 50.0, 4);
        assert_eq!(pts.len(), 4);
        // Smoothstep at t=0.25 is 3*(0.0625)-2*(0.015625) = 0.15625 (< 0.25 linear).
        assert!((pts[0].0 - 15.625).abs() < 1e-6);
        assert!((pts[0].1 - 7.8125).abs() < 1e-6);
        assert_eq!(pts[3], (100.0, 50.0));
    }

    #[test]
    fn is_interactive_ax_role_filters_correctly() {
        assert!(is_interactive_ax_role("button"));
        assert!(is_interactive_ax_role("SearchBox"));
        assert!(is_interactive_ax_role("menuitem"));
        assert!(!is_interactive_ax_role("StaticText"));
        assert!(!is_interactive_ax_role("generic"));
    }

    #[test]
    fn dom_extractor_skips_custom_element_containers() {
        assert!(DOM_EXTRACTOR_SCRIPT.contains("isCustomElement"));
        assert!(DOM_EXTRACTOR_SCRIPT.contains("hasExplicitInteractiveRole"));
        assert!(DOM_EXTRACTOR_SCRIPT.contains("isFocusableViaTabindex"));
        assert!(DOM_EXTRACTOR_SCRIPT.contains("tag.includes('-')"));
    }

    #[test]
    fn dom_extractor_accounts_for_iframe_offset_in_visibility() {
        assert!(DOM_EXTRACTOR_SCRIPT.contains("offsetX + r.right"));
        assert!(DOM_EXTRACTOR_SCRIPT.contains("offsetY + r.bottom"));
    }
}
