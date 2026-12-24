//! Shared selector / `@eN` element-reference resolution used by every native
//! browser action so refs from `browser_get_elements` work consistently.

/// Convert a user/agent selector into a CSS selector understood by the DOM.
/// `@e1`, `@e2`, ... map to the `data-kryth-ref` attribute stamped by
/// `browser_get_elements`. Other `@...` strings are rejected instead of being
/// silently treated as CSS.
pub fn normalize(selector: &str) -> Result<String, String> {
    let trimmed = selector.trim();
    if trimmed.is_empty() {
        return Err("Empty selector. Provide a CSS selector or an @eN element reference.".to_string());
    }
    if let Some(rest) = trimmed.strip_prefix('@') {
        if rest.starts_with('e') && rest.len() > 1 && rest[1..].chars().all(|c| c.is_ascii_digit()) {
            return Ok(format!("[data-kryth-ref=\"{}\"]", trimmed));
        }
        return Err(format!(
            "Unknown element reference '{}'. Use a ref returned by get_elements, for example @e1.",
            trimmed
        ));
    }
    Ok(trimmed.to_string())
}

/// Human-readable lookup error that distinguishes a stale `@eN` reference
/// from a missing CSS selector.
pub fn lookup_error(original: &str, invalid_css: bool) -> String {
    let trimmed = original.trim();
    if trimmed.starts_with('@') {
        return format!(
            "STALE_ELEMENT_REFERENCE: element reference '{}' is not present in the current page. The page may have navigated or the element was removed; call get_elements again.",
            trimmed
        );
    }
    if invalid_css {
        return format!("INVALID_SELECTOR: '{}' is not a valid CSS selector.", trimmed);
    }
    format!("ELEMENT_NOT_FOUND: no element matches selector '{}'.", trimmed)
}

/// JS snippet that resolves a normalized CSS selector safely and reports
/// whether the query itself was invalid.
pub const JS_RESOLVE_HELPER: &str = r#"function __krythQueryDeep(root, sel, out) {
  var list = root.querySelectorAll(sel);
  for (var i = 0; i < list.length; i++) out.push(list[i]);
  var all = root.querySelectorAll('*');
  for (var j = 0; j < all.length; j++) {
    if (all[j].shadowRoot) __krythQueryDeep(all[j].shadowRoot, sel, out);
  }
}
function __krythIsEditable(el) {
  if (!el) return false;
  var tag = (el.tagName || '').toLowerCase();
  return tag === 'input' || tag === 'textarea' || !!el.isContentEditable;
}
function __krythFind(sel, preferEditable) {
  try {
    var m = /^\[data-kryth-ref="(@e\d+)"\]$/.exec(sel);
    if (m && window.__krythElements && typeof window.__krythElements.getEl === 'function') {
      var live = window.__krythElements.getEl(m[1]);
      if (live) return { el: live, invalid: false };
    }
    var matches = [];
    __krythQueryDeep(document, sel, matches);
    if (preferEditable && matches.length > 0) {
      for (var i = 0; i < matches.length; i++) {
        if (__krythIsEditable(matches[i]) && __krythVisible(matches[i])) {
          return { el: matches[i], invalid: false };
        }
      }
      for (var j = 0; j < matches.length; j++) {
        if (__krythIsEditable(matches[j])) {
          return { el: matches[j], invalid: false };
        }
      }
    }
    return { el: matches[0] || null, invalid: false };
  }
  catch (e) { return { el: null, invalid: true }; }
}
function __krythVisible(el) {
  if (!el || !el.isConnected) return false;
  var r = el.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) return false;
  var s = window.getComputedStyle(el);
  if (!s) return true;
      return s.display !== 'none' && s.visibility !== 'hidden' && s.visibility !== 'collapse' && s.opacity !== '0';
}"#;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_at_refs_to_data_attribute() {
        assert_eq!(
            normalize("@e1").unwrap(),
            "[data-kryth-ref=\"@e1\"]"
        );
        assert_eq!(
            normalize("  @e15 ").unwrap(),
            "[data-kryth-ref=\"@e15\"]"
        );
    }

    #[test]
    fn rejects_unknown_at_references() {
        assert!(normalize("@foo").unwrap_err().contains("Unknown element reference"));
        assert!(normalize("@").unwrap_err().contains("Unknown element reference"));
        assert!(normalize("@e").unwrap_err().contains("Unknown element reference"));
    }

    #[test]
    fn passes_css_selectors_and_rejects_empty() {
        assert_eq!(normalize("  button.submit ").unwrap(), "button.submit");
        assert!(normalize("   ").unwrap_err().contains("Empty selector"));
    }

    #[test]
    fn lookup_errors_distinguish_stale_refs_and_selector_syntax() {
        assert!(lookup_error("@e4", false).contains("STALE_ELEMENT_REFERENCE"));
        assert!(lookup_error("button[", true).contains("INVALID_SELECTOR"));
        assert!(lookup_error("button.submit", false).contains("ELEMENT_NOT_FOUND"));
    }
}
