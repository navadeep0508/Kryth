use crate::{AppState, BrowserResult, BrowserRuntime, validate_generation};
use serde_json::{json, Value};
use std::sync::Arc;
use std::time::Duration;
use tauri::State;

fn rt(state: &AppState) -> Result<Arc<BrowserRuntime>, String> {
    crate::runtime_of(state)
}

#[tauri::command]
pub async fn browser_hover(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let selector = crate::browser::selector::normalize(&selector)?;
    // resolve node + box model center
    let doc = runtime
        .cdp
        .send_session(crate::browser::cdp::dom::GET_DOCUMENT, json!({}), &session)
        .await?;
    let root = doc.get("root").and_then(|r| r.get("nodeId")).and_then(|v| v.as_i64()).ok_or("No document root")?;
    let node = runtime
        .cdp
        .send_session(crate::browser::cdp::dom::QUERY_SELECTOR, json!({"nodeId": root, "selector": selector}), &session)
        .await?;
    let node_id = node.get("nodeId").and_then(|v| v.as_i64()).ok_or_else(|| format!("Element not found: {}", selector))?;
    let bm = runtime
        .cdp
        .send_session(crate::browser::cdp::dom::GET_BOX_MODEL, json!({"nodeId": node_id}), &session)
        .await?;
    let content = bm.get("model").and_then(|m| m.get("content")).and_then(|v| v.as_array()).ok_or("No box model")?;
    if content.len() < 8 {
        return Err("Invalid box model".to_string());
    }
    let x = (content[0].as_f64().unwrap_or(0.0) + content[2].as_f64().unwrap_or(0.0)) / 2.0;
    let y = (content[1].as_f64().unwrap_or(0.0) + content[5].as_f64().unwrap_or(0.0)) / 2.0;
    runtime
        .cdp
        .send_session(crate::browser::cdp::input::DISPATCH_MOUSE_EVENT, json!({"type":"mouseMoved","x":x,"y":y}), &session)
        .await?;
    Ok(BrowserResult { ok: true, browser_id: Some(runtime.browser_id.clone()), tab_id: Some(target_id), url: None, title: None, error: None })
}

#[tauri::command]
pub async fn browser_double_click(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let selector = crate::browser::selector::normalize(&selector)?;
    let doc = runtime.cdp.send_session(crate::browser::cdp::dom::GET_DOCUMENT, json!({}), &session).await?;
    let root = doc.get("root").and_then(|r| r.get("nodeId")).and_then(|v| v.as_i64()).ok_or("No document root")?;
    let node = runtime.cdp.send_session(crate::browser::cdp::dom::QUERY_SELECTOR, json!({"nodeId": root, "selector": selector}), &session).await?;
    let node_id = node.get("nodeId").and_then(|v| v.as_i64()).ok_or_else(|| format!("Element not found: {}", selector))?;
    let bm = runtime.cdp.send_session(crate::browser::cdp::dom::GET_BOX_MODEL, json!({"nodeId": node_id}), &session).await?;
    let content = bm.get("model").and_then(|m| m.get("content")).and_then(|v| v.as_array()).ok_or("No box model")?;
    if content.len() < 8 { return Err("Invalid box model".to_string()); }
    let x = (content[0].as_f64().unwrap_or(0.0) + content[2].as_f64().unwrap_or(0.0)) / 2.0;
    let y = (content[1].as_f64().unwrap_or(0.0) + content[5].as_f64().unwrap_or(0.0)) / 2.0;
    for count in [1i64, 2] {
        runtime.cdp.send_session(crate::browser::cdp::input::DISPATCH_MOUSE_EVENT, json!({"type":"mousePressed","x":x,"y":y,"button":"left","clickCount":count}), &session).await?;
        runtime.cdp.send_session(crate::browser::cdp::input::DISPATCH_MOUSE_EVENT, json!({"type":"mouseReleased","x":x,"y":y,"button":"left","clickCount":count}), &session).await?;
    }
    Ok(BrowserResult { ok: true, browser_id: Some(runtime.browser_id.clone()), tab_id: Some(target_id), url: None, title: None, error: None })
}

#[tauri::command]
pub async fn browser_press(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    key: String,
    selector: Option<String>,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    if let Some(sel) = selector.as_deref().filter(|s| !s.is_empty()) {
        let sel = crate::browser::selector::normalize(sel)?;
        let expr = format!("(function(){{var el=document.querySelector({}); if(!el) return false; el.focus(); return true;}})()", serde_json::to_string(&sel).unwrap_or_default());
        let _ = runtime.cdp.send_session(crate::browser::cdp::runtime::EVALUATE, json!({"expression": expr, "returnByValue": true}), &session).await;
    }
    runtime.cdp.send_session(crate::browser::cdp::input::DISPATCH_KEY_EVENT, json!({"type":"keyDown","key": key}), &session).await?;
    runtime.cdp.send_session(crate::browser::cdp::input::DISPATCH_KEY_EVENT, json!({"type":"keyUp","key": key}), &session).await?;
    Ok(BrowserResult { ok: true, browser_id: Some(runtime.browser_id.clone()), tab_id: Some(target_id), url: None, title: None, error: None })
}

#[tauri::command]
pub async fn browser_wait(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    ms: Option<i64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let _ = crate::session_of(&runtime, tab_id.as_deref())?;
    let duration = ms.unwrap_or(1000).clamp(0, 30000);
    tokio::time::sleep(Duration::from_millis(duration as u64)).await;
    Ok(json!({"ok": true, "waited_ms": duration}))
}

#[tauri::command]
pub async fn browser_wait_for(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    text: Option<String>,
    selector: Option<String>,
    url_contains: Option<String>,
    timeout_ms: Option<i64>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let timeout = timeout_ms.unwrap_or(5000).clamp(100, 30000);

    let selector_pair: Option<(String, String)> = match selector
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        Some(raw) => match crate::browser::selector::normalize(raw) {
            Ok(css) => Some((raw.to_string(), css)),
            Err(error) => {
                return Ok(json!({
                    "ok": false,
                    "matched": false,
                    "code": "INVALID_SELECTOR",
                    "error": error,
                    "selector": raw,
                    "tab_id": target_id,
                }));
            }
        },
        None => None,
    };
    let selector_raw = selector_pair.as_ref().map(|(raw, _)| raw.clone());
    let selector_css = selector_pair.as_ref().map(|(_, css)| css.clone());
    let text_need = text.filter(|s| !s.is_empty());
    let url_need = url_contains.filter(|s| !s.is_empty());

    let template = r#"(function(){
      var selRaw = __SEL_RAW__;
      var css = __SEL_CSS__;
      var needText = __NEED_TEXT__;
      var needUrl = __NEED_URL__;
      var timeoutMs = __TIMEOUT__;
      var started = Date.now();
      return new Promise(function(resolve){
        var done = false, observer = null, interval = null, timer = null;
        function finish(result){
          if (done) return;
          done = true;
          if (observer) { try { observer.disconnect(); } catch(e) {} }
          if (interval) clearInterval(interval);
          if (timer) clearTimeout(timer);
          resolve(result);
        }
        function check(){
          var url = location.href || '';
          var missing = [];
          var reason = '';
          var ok = true;
          if (css) {
            var el = null, invalid = false;
            try { el = document.querySelector(css); } catch(e) { invalid = true; }
            if (invalid) { finish({matched:false, reason:'invalid-selector', url:url}); return true; }
            if (!el) {
              ok = false; reason = 'missing-element'; missing.push('selector:' + selRaw);
            } else {
              var r = el.getBoundingClientRect();
              var s = window.getComputedStyle(el);
              var visible = r.width > 0 && r.height > 0 && s && s.display !== 'none' && s.visibility !== 'hidden' && s.visibility !== 'collapse' && s.opacity !== '0';
              if (!visible) { ok = false; if (!reason) reason = 'element-hidden'; missing.push('visible:' + selRaw); }
            }
          }
          if (needText) {
            var body = document.body;
            var txt = body ? (body.innerText || body.textContent || '') : '';
            if (txt.indexOf(needText) < 0) { ok = false; if (!reason) reason = 'missing-text'; missing.push('text:' + needText); }
          }
          if (needUrl) {
            if (url.indexOf(needUrl) < 0) { ok = false; if (!reason) reason = 'url-mismatch'; missing.push('url_contains:' + needUrl); }
          }
          if (ok) { finish({matched:true, url:url, elapsedMs: Date.now() - started}); return true; }
          return {url:url, reason:reason, missing:missing};
        }
        var immediate = check();
        if (immediate === true) return;
        var last = immediate || {};
        var poll = function(){ var r = check(); if (r && r !== true) last = r; };
        try {
          observer = new MutationObserver(poll);
          observer.observe(document.documentElement || document.body || document, {subtree:true, childList:true, attributes:true, characterData:true});
        } catch(e) {}
        interval = setInterval(poll, 100);
        timer = setTimeout(function(){
          finish({matched:false, reason:last.reason || 'timeout', url:location.href || '', missing:last.missing || []});
        }, timeoutMs);
      });
    })()"#;
    let expr = template
        .replace("__SEL_RAW__", &serde_json::to_string(&selector_raw).unwrap_or_else(|_| "null".into()))
        .replace("__SEL_CSS__", &serde_json::to_string(&selector_css).unwrap_or_else(|_| "null".into()))
        .replace("__NEED_TEXT__", &serde_json::to_string(&text_need).unwrap_or_else(|_| "null".into()))
        .replace("__NEED_URL__", &serde_json::to_string(&url_need).unwrap_or_else(|_| "null".into()))
        .replace("__TIMEOUT__", &timeout.to_string());
    let result = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true, "awaitPromise": true }),
            &session,
        )
        .await?;
    if let Some(exception) = result.get("exceptionDetails") {
        return Ok(json!({
            "ok": false, "matched": false, "code": "WAIT_EVALUATION_FAILED",
            "error": format!("wait_for could not run in tab {}: {}", target_id, exception.get("text").and_then(|v| v.as_str()).unwrap_or("JavaScript error")),
            "tab_id": target_id, "timeout_ms": timeout,
        }));
    }
    let value = result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(json!({}));
    let matched = value.get("matched").and_then(|v| v.as_bool()).unwrap_or(false);
    let url = value.get("url").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if matched {
        return Ok(json!({
            "ok": true,
            "status": "matched",
            "matched": true,
            "url": url,
            "tab_id": target_id,
            "elapsed_ms": value.get("elapsedMs").and_then(|v| v.as_i64()).unwrap_or(0),
        }));
    }
    let reason = value.get("reason").and_then(|v| v.as_str()).unwrap_or("timeout").to_string();
    let mut conditions: Vec<String> = Vec::new();
    if let Some(raw) = &selector_raw { conditions.push(format!("selector={raw}")); }
    if let Some(t) = &text_need { conditions.push(format!("text={t}")); }
    if let Some(u) = url_need.as_ref() { conditions.push(format!("url_contains={u}")); }
    let detail = match reason.as_str() {
        "missing-element" => "the element was not found",
        "element-hidden" => "the element exists but is not visible",
        "missing-text" => "the expected text was not found in the page",
        "url-mismatch" => "the page URL did not contain the expected substring",
        "invalid-selector" => "the selector is not valid CSS or the @eN reference is stale",
        _ => "the condition was not satisfied",
    };
    let error_text = format!(
        "WAIT_TIMEOUT: timed out after {}ms in tab {} waiting for {}{}.",
        timeout,
        target_id,
        if conditions.is_empty() { "the requested condition".to_string() } else { conditions.join(", ") },
        if reason == "timeout" { String::new() } else { format!(" ({}, {})", reason, detail) }
    );
    Ok(json!({
        "ok": false,
        "matched": false,
        "code": "WAIT_TIMEOUT",
        "status": "timeout",
        "error": error_text,
        "reason": reason,
        "selector": selector_raw,
        "tab_id": target_id,
        "timeout_ms": timeout,
        "url": url,
    }))
}

#[tauri::command]
pub async fn browser_select_option(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    value: String,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let css = match crate::browser::selector::normalize(&selector) {
        Ok(css) => css,
        Err(error) => {
            return Ok(json!({
                "ok": false,
                "code": "INVALID_SELECTOR",
                "error": error,
                "selector": selector,
                "tab_id": target_id,
            }));
        }
    };
    let template = r#"(function(){
      __HELPER__
      var found = __krythFind(__CSS__);
      if (found.invalid) return {ok:false, code:'INVALID_SELECTOR', error:'The selector is not valid CSS.'};
      var el = found.el;
      if (!el) return {ok:false, code:'SELECT_ELEMENT_NOT_FOUND', error:'No matching <select> element was found.'};
      var tag = (el.tagName || '').toLowerCase();
      if (tag !== 'select') return {ok:false, code:'NOT_A_SELECT_ELEMENT', error:'The matched element is a <' + tag + '>, not a <select>.'};
      if (el.disabled) return {ok:false, code:'SELECT_DISABLED', error:'The <select> element is disabled.'};
      var want = __VALUE__;
      var index = -1;
      for (var i = 0; i < el.options.length; i++) {
        var opt = el.options[i];
        if (opt.value === want) { index = i; break; }
      }
      if (index < 0) {
        for (var j = 0; j < el.options.length; j++) {
          if ((el.options[j].text || '').trim() === String(want).trim()) { index = j; break; }
        }
      }
      if (index < 0 && /^\d+$/.test(String(want))) {
        var numeric = parseInt(String(want), 10);
        if (numeric >= 0 && numeric < el.options.length) index = numeric;
      }
      if (index < 0) {
        var labels = [];
        for (var k = 0; k < Math.min(el.options.length, 12); k++) labels.push((el.options[k].value || '') + '=' + (el.options[k].text || '').trim());
        return {ok:false, code:'OPTION_NOT_FOUND', error:'Option "' + String(want) + '" was not found. Available options: ' + labels.join(', ')};
      }
      try { el.focus(); } catch(e) {}
      el.selectedIndex = index;
      var changed = true;
      try {
        el.dispatchEvent(new Event('input', {bubbles:true}));
        el.dispatchEvent(new Event('change', {bubbles:true}));
      } catch(e) { changed = false; }
      var chosen = el.options[index];
      var verified = el.value === chosen.value && el.selectedIndex === index && changed;
      return {
        ok: verified,
        verified: verified,
        code: verified ? '' : 'SELECTION_NOT_APPLIED',
        error: verified ? '' : 'The option could not be selected or change events failed.',
        value: el.value,
        label: (chosen.text || '').trim(),
        index: index
      };
    })()"#;
    let expr = template
        .replace("__HELPER__", crate::browser::selector::JS_RESOLVE_HELPER)
        .replace("__CSS__", &serde_json::to_string(&css).unwrap_or_default())
        .replace("__VALUE__", &serde_json::to_string(&value).unwrap_or_default());
    let result = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true }),
            &session,
        )
        .await?;
    let value_obj = result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(json!({}));
    let ok = value_obj.get("ok").and_then(|v| v.as_bool()).unwrap_or(false);
    let mut object = value_obj.as_object().cloned().unwrap_or_default();
    object.insert("ok".to_string(), json!(ok));
    object.insert("success".to_string(), json!(ok));
    object.insert("selector".to_string(), json!(selector));
    object.insert("tab_id".to_string(), json!(target_id));
    if ok {
        object.insert("action".to_string(), json!("select_option"));
    } else {
        let code = object.get("code").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let fallback = match code.as_str() {
            "INVALID_SELECTOR" => crate::browser::selector::lookup_error(&selector, true),
            "SELECT_ELEMENT_NOT_FOUND" => format!("No matching <select> element was found for '{}'.", selector),
            "NOT_A_SELECT_ELEMENT" => format!("Element '{}' is not a <select> element.", selector),
            _ => format!("select_option failed for '{}'.", selector),
        };
        if object.get("error").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).is_none() {
            object.insert("error".to_string(), json!(fallback));
        }
    }
    Ok(Value::Object(object))
}

#[tauri::command]
pub async fn browser_focus(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let selector = crate::browser::selector::normalize(&selector)?;
    let expr = format!("(function(){{var el=document.querySelector({}); if(!el) return false; el.focus(); return true;}})()", serde_json::to_string(&selector).unwrap_or_default());
    let result = runtime.cdp.send_session(crate::browser::cdp::runtime::EVALUATE, json!({"expression": expr, "returnByValue": true}), &session).await?;
    let ok = result.get("result").and_then(|r| r.get("value")).and_then(|v| v.as_bool()).unwrap_or(false);
    if !ok {
        return Err(format!("Element not found: {}", selector));
    }
    Ok(BrowserResult { ok: true, browser_id: Some(runtime.browser_id.clone()), tab_id: Some(target_id), url: None, title: None, error: None })
}

#[tauri::command]
pub async fn browser_get_elements(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    wait_for_selector: Option<String>,
    include_shadow_dom: Option<bool>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (_target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;

    // If wait_for_selector is provided, wait for the element to appear
    if let Some(selector) = wait_for_selector {
        let wait_script = format!(
            r#"(function() {{
                const sel = {};
                return new Promise((resolve) => {{
                    const check = () => {{
                        const el = document.querySelector(sel);
                        if (el) {{ resolve(true); return; }}
                        requestAnimationFrame(check);
                    }};
                    check();
                    setTimeout(() => resolve(false), 10000);
                }});
            }})()"#,
            serde_json::to_string(&selector).unwrap_or_default()
        );
        let _ = runtime
            .cdp
            .send_session(
                crate::browser::cdp::runtime::EVALUATE,
                json!({ "expression": wait_script, "returnByValue": true, "awaitPromise": true }),
                &session,
            )
            .await;
    }

    let include_shadow = include_shadow_dom.unwrap_or(false);
    let script = if include_shadow {
        r#"() => {
            const sel = 'a,button,input,textarea,select,[role="button"],[role="link"],[role="textbox"],[contenteditable="true"],ytd-video-renderer a#video-title,ytd-video-renderer a#thumbnail,ytd-rich-item-renderer a#video-title,ytd-rich-grid-media a#video-title';
            const nodes = Array.from(document.querySelectorAll(sel)).filter((el)=>{
                const r=el.getBoundingClientRect();
                if(r.width<=0||r.height<=0) return false;
                const st=window.getComputedStyle(el);
                if(st.visibility==='hidden'||st.display==='none') return false;
                if(st.pointerEvents==='none') return false;
                if(el.getAttribute('aria-hidden')==='true') return false;
                if(el.type==='hidden') return false;
                return true;
            }).slice(0,200);
            return nodes.map((el,i)=>{
                const ref='@e'+(i+1);
                el.setAttribute('data-kryth-ref',ref);
                const label=(el.getAttribute('aria-label')||el.innerText||el.value||el.getAttribute('placeholder')||'').trim().slice(0,120);
                return {ref,tag:el.tagName.toLowerCase(),role:el.getAttribute('role')||'',text:label,name:el.getAttribute('name')||'',type:el.getAttribute('type')||'',id:el.id||'',bounds:{x:Math.round(el.getBoundingClientRect().x),y:Math.round(el.getBoundingClientRect().y),width:Math.round(el.getBoundingClientRect().width),height:Math.round(el.getBoundingClientRect().height)}};
            });
        }"#
    } else {
        r#"() => {
            const sel = 'a,button,input,textarea,select,[role="button"],[role="link"],[role="textbox"],[contenteditable="true"]';
            const nodes = Array.from(document.querySelectorAll(sel)).filter((el)=>{
                const r=el.getBoundingClientRect();
                if(r.width<=0||r.height<=0) return false;
                const st=window.getComputedStyle(el);
                if(st.visibility==='hidden'||st.display==='none') return false;
                if(st.pointerEvents==='none') return false;
                if(el.getAttribute('aria-hidden')==='true') return false;
                if(el.type==='hidden') return false;
                return true;
            }).slice(0,200);
            return nodes.map((el,i)=>{
                const ref='@e'+(i+1);
                el.setAttribute('data-kryth-ref',ref);
                const label=(el.getAttribute('aria-label')||el.innerText||el.value||el.getAttribute('placeholder')||'').trim().slice(0,120);
                return {ref,tag:el.tagName.toLowerCase(),role:el.getAttribute('role')||'',text:label,name:el.getAttribute('name')||'',type:el.getAttribute('type')||'',id:el.id||'',bounds:{x:Math.round(el.getBoundingClientRect().x),y:Math.round(el.getBoundingClientRect().y),width:Math.round(el.getBoundingClientRect().width),height:Math.round(el.getBoundingClientRect().height)}};
            });
        }"#
    };
    let expr = format!("({})()", script);
    let result = runtime.cdp.send_session(crate::browser::cdp::runtime::EVALUATE, json!({"expression": expr, "returnByValue": true}), &session).await?;
    let value = result.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(Value::Null);
    Ok(json!({"ok": true, "elements": value}))
}

#[tauri::command]
pub async fn browser_get_accessibility_tree(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (_target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let _ = runtime.cdp.send_session("Accessibility.enable", json!({}), &session).await;
    let result = runtime.cdp.send_session("Accessibility.getFullAXTree", json!({}), &session).await?;
    let nodes = result.get("nodes").cloned().unwrap_or(Value::Null);
    Ok(json!({"ok": true, "nodes": nodes}))
}

#[tauri::command]
pub async fn browser_get_computed_styles(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    script: Option<String>,
    selector: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (_target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;

    let selector = selector.filter(|s| !s.trim().is_empty());
    let expr = if let Some(raw_selector) = selector.as_deref() {
        let css = match crate::browser::selector::normalize(raw_selector) {
            Ok(css) => css,
            Err(error) => {
                return Ok(json!({
                    "ok": false,
                    "code": "INVALID_SELECTOR",
                    "error": error,
                    "selector": raw_selector,
                }));
            }
        };
        let template = r#"(function(){
          __HELPER__
          var found = __krythFind(__CSS__);
          if (found.invalid) return JSON.stringify({success:false, code:'INVALID_SELECTOR', error:'The selector is not valid CSS.'});
          var el = found.el;
          if (!el) return JSON.stringify({success:false, code:'ELEMENT_NOT_FOUND', error:'No element matches the requested selector or reference.'});
          var s = window.getComputedStyle(el);
          var props = ['display','position','visibility','opacity','color','backgroundColor','backgroundImage','fontFamily','fontSize','fontWeight','lineHeight','letterSpacing','textAlign','padding','margin','borderRadius','border','boxShadow','width','height','overflowX','overflowY','flexDirection','flexWrap','justifyContent','alignItems','gap'];
          var styles = {};
          for (var i = 0; i < props.length; i++) styles[props[i]] = s ? (s[props[i]] || '') : '';
          var r = el.getBoundingClientRect();
          var txt = String(el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120);
          return JSON.stringify({success:true, element:__RAW__, tagName:(el.tagName || '').toUpperCase(), selector:__CSS__, text:txt, rect:{top:r.top, left:r.left, width:r.width, height:r.height}, styles:styles});
        })()"#;
        template
            .replace("__HELPER__", crate::browser::selector::JS_RESOLVE_HELPER)
            .replace("__CSS__", &serde_json::to_string(&css).unwrap_or_default())
            .replace("__RAW__", &serde_json::to_string(raw_selector).unwrap_or_default())
    } else if let Some(script) = script.filter(|s| !s.trim().is_empty()) {
        let trimmed = script.trim();
        if trimmed.starts_with("return") {
            format!("(function() {{\n{script}\n}})()")
        } else {
            format!("(function() {{ return ({script}); }})()")
        }
    } else {
        r#"(function(){var out=[];var nodes=document.querySelectorAll('body *');for(var i=0;i<Math.min(nodes.length,80);i++){var el=nodes[i];var r=el.getBoundingClientRect();if(!r||r.width<1||r.height<1)continue;var s=window.getComputedStyle(el);var styles={};['display','color','backgroundColor','fontSize','padding','margin','borderRadius'].forEach(function(p){styles[p]=s[p]||''});out.push({tag:el.tagName.toLowerCase(),selector:el.id?'#'+el.id:el.className?'.'+String(el.className).split(' ')[0]:el.tagName.toLowerCase(),styles:styles});}return JSON.stringify({success:true, element:'page', styles:{elements:out}});})()"#.to_string()
    };

    let result = runtime
        .cdp
        .send_session(
            crate::browser::cdp::runtime::EVALUATE,
            json!({ "expression": expr, "returnByValue": true, "awaitPromise": true }),
            &session,
        )
        .await?;
    if let Some(exception) = result.get("exceptionDetails") {
        return Ok(json!({
            "ok": false,
            "code": "COMPUTED_STYLES_EVALUATION_FAILED",
            "error": format!("get_computed_styles JavaScript failed: {}", exception.get("text").and_then(|v| v.as_str()).unwrap_or("unknown error")),
            "selector": selector,
        }));
    }
    let value = result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(Value::Null);
    let text = match value {
        Value::Null => String::new(),
        Value::String(text) => text,
        other => other.to_string(),
    };
    if text.trim().is_empty() {
        return Ok(json!({
            "ok": false,
            "code": "COMPUTED_STYLES_EMPTY_PAYLOAD",
            "error": "get_computed_styles returned an empty payload.",
            "selector": selector,
        }));
    }
    let parsed: Option<Value> = serde_json::from_str(&text).ok();
    if let Some(obj) = parsed.as_ref() {
        if obj.get("success").and_then(|v| v.as_bool()) == Some(false) {
            let code = obj.get("code").and_then(|v| v.as_str()).unwrap_or("ELEMENT_NOT_FOUND");
            let error = if code == "INVALID_SELECTOR" && selector.is_some() {
                crate::browser::selector::lookup_error(selector.as_deref().unwrap_or(""), true)
            } else if code == "ELEMENT_NOT_FOUND" && selector.is_some() {
                crate::browser::selector::lookup_error(selector.as_deref().unwrap_or(""), false)
            } else {
                obj.get("error")
                    .and_then(|v| v.as_str())
                    .unwrap_or("Computed styles are unavailable for this element.")
                    .to_string()
            };
            return Ok(json!({
                "ok": false,
                "code": code,
                "error": error,
                "selector": selector,
                "text": text,
            }));
        }
    }
    Ok(json!({
        "ok": true,
        "text": text,
        "selector": selector,
        "computed": parsed.unwrap_or(Value::Null),
    }))
}

#[tauri::command]
pub async fn browser_element_screenshot(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let selector = crate::browser::selector::normalize(&selector)?;
    let (_target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let doc = runtime.cdp.send_session(crate::browser::cdp::dom::GET_DOCUMENT, json!({}), &session).await?;
    let root = doc.get("root").and_then(|r| r.get("nodeId")).and_then(|v| v.as_i64()).ok_or("No document root")?;
    let node = runtime.cdp.send_session(crate::browser::cdp::dom::QUERY_SELECTOR, json!({"nodeId": root, "selector": selector}), &session).await?;
    let node_id = node.get("nodeId").and_then(|v| v.as_i64()).ok_or_else(|| format!("Element not found: {}", selector))?;
    let bm = runtime.cdp.send_session(crate::browser::cdp::dom::GET_BOX_MODEL, json!({"nodeId": node_id}), &session).await?;
    let content = bm.get("model").and_then(|m| m.get("content")).and_then(|v| v.as_array()).ok_or("No box model")?;
    if content.len() < 8 { return Err("Invalid box model".to_string()); }
    let x = content[0].as_f64().unwrap_or(0.0);
    let y = content[1].as_f64().unwrap_or(0.0);
    let width = content[2].as_f64().unwrap_or(0.0) - x;
    let height = content[5].as_f64().unwrap_or(0.0) - y;
    let result = runtime.cdp.send_session(crate::browser::cdp::page::CAPTURE_SCREENSHOT, json!({"format":"png","clip":{"x":x,"y":y,"width":width,"height":height,"scale":1.0}}), &session).await?;
    let data = result.get("data").and_then(|v| v.as_str()).unwrap_or("").to_string();
    Ok(json!({"ok": true, "screenshot": data}))
}

#[tauri::command]
pub async fn browser_verify(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    text: Option<String>,
    selector: Option<String>,
    url_contains: Option<String>,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (_target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let mut checks: Vec<String> = Vec::new();
    if let Some(u) = &url_contains {
        checks.push(format!("location.href.includes({})", serde_json::to_string(u).unwrap_or_default()));
    }
    if let Some(s) = &selector {
        let css = crate::browser::selector::normalize(s)?;
        checks.push(format!("document.querySelectorAll({}).length>0", serde_json::to_string(&css).unwrap_or_default()));
    }
    if let Some(t) = &text {
        checks.push(format!("(document.body?document.body.innerText:'').includes({})", serde_json::to_string(t).unwrap_or_default()));
    }
    let cond = if checks.is_empty() { "true".to_string() } else { checks.join(" && ") };
    let expr = format!("(function(){{return {{matched: ({}), url: location.href}};}})()", cond);
    let result = runtime.cdp.send_session(crate::browser::cdp::runtime::EVALUATE, json!({"expression": expr, "returnByValue": true}), &session).await?;
    let val = result.get("result").and_then(|r| r.get("value"));
    let matched = val.and_then(|x| x.get("matched")).and_then(|b| b.as_bool()).unwrap_or(false);
    let url = val.and_then(|x| x.get("url")).and_then(|s| s.as_str()).unwrap_or("").to_string();
    Ok(json!({"ok": true, "verified": matched, "url": url}))
}

#[tauri::command]
pub async fn browser_resize_viewport(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    width: f64,
    height: f64,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let target_w = width.round() as i64;
    let target_h = height.round() as i64;
    runtime.cdp.send_session("Emulation.setDeviceMetricsOverride", json!({"width": target_w, "height": target_h, "deviceScaleFactor": 1.0, "mobile": false}), &session).await?;
    // Verify the resize actually took effect before returning, so a following
    // capture_screenshot does not race the emulation update.
    let mut applied = false;
    let mut last_w = 0.0;
    let mut last_h = 0.0;
    for _ in 0..40 {
        let metrics = crate::read_page_metrics(&runtime.cdp, &session).await?;
        last_w = metrics.get("viewport_width").and_then(|v| v.as_f64()).unwrap_or(0.0);
        last_h = metrics.get("viewport_height").and_then(|v| v.as_f64()).unwrap_or(0.0);
        if (last_w.round() as i64 - target_w).abs() <= 1 && (last_h.round() as i64 - target_h).abs() <= 1 {
            applied = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    if !applied {
        return Err(format!(
            "BROWSER_RESIZE_NOT_APPLIED: requested {target_w}x{target_h}, live viewport is {:.0}x{:.0}",
            last_w, last_h
        ));
    }
    Ok(BrowserResult { ok: true, browser_id: Some(runtime.browser_id.clone()), tab_id: Some(target_id), url: None, title: None, error: None })
}

fn validate_upload_path(path: &str) -> Result<String, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("BROWSER_UPLOAD_INVALID_PATH: file path is empty".to_string());
    }
    let candidate = std::path::PathBuf::from(trimmed);
    if !candidate.exists() {
        return Err(format!("BROWSER_UPLOAD_INVALID_PATH: file does not exist: {trimmed}"));
    }
    if !candidate.is_file() {
        return Err(format!("BROWSER_UPLOAD_INVALID_PATH: path is not a regular file: {trimmed}"));
    }
    Ok(candidate.to_string_lossy().to_string())
}

fn stale_node_error(message: &str) -> bool {
    let lowered = message.to_ascii_lowercase();
    lowered.contains("could not find node with given id")
        || lowered.contains("no node with given id")
        || lowered.contains("node is detached")
        || lowered.contains("document")
}

fn is_file_input_description(response: &Value) -> Result<bool, String> {
    let node = response
        .get("node")
        .ok_or_else(|| "BROWSER_UPLOAD_DESCRIBE_FAILED: DOM.describeNode returned no node".to_string())?;
    let node_name = node
        .get("nodeName")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_ascii_uppercase();
    if node_name != "INPUT" {
        return Ok(false);
    }
    let attributes = node
        .get("attributes")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    for pair in attributes.chunks(2) {
        if pair.len() < 2 {
            continue;
        }
        let name = pair[0].as_str().unwrap_or("");
        let value = pair[1].as_str().unwrap_or("");
        if name.eq_ignore_ascii_case("type") && value.eq_ignore_ascii_case("file") {
            return Ok(true);
        }
    }
    Ok(false)
}

#[tauri::command]
pub async fn browser_upload_file_native(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    path: String,
    _generation: Option<u64>,
) -> Result<Value, String> {
    let runtime = rt(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = crate::session_of(&runtime, tab_id.as_deref())?;
    let selector = match crate::browser::selector::normalize(&selector) {
        Ok(value) => value,
        Err(err) => return Ok(json!({"ok": false, "error": err})),
    };
    let canonical_path = match validate_upload_path(&path) {
        Ok(value) => value,
        Err(err) => return Ok(json!({"ok": false, "error": err})),
    };

    let mut last_stale = String::new();
    for attempt in 0..2 {
        let doc = match runtime
            .cdp
            .send_session(crate::browser::cdp::dom::GET_DOCUMENT, json!({}), &session)
            .await
        {
            Ok(doc) => doc,
            Err(err) => {
                return Ok(json!({
                    "ok": false,
                    "error": format!("BROWSER_UPLOAD_DOCUMENT_FAILED: {err}")
                }))
            }
        };
        let root = match doc.get("root").and_then(|r| r.get("nodeId")).and_then(|v| v.as_i64()) {
            Some(value) => value,
            None => {
                return Ok(json!({
                    "ok": false,
                    "error": "BROWSER_UPLOAD_DOCUMENT_FAILED: document has no root node"
                }))
            }
        };
        let node = match runtime
            .cdp
            .send_session(
                crate::browser::cdp::dom::QUERY_SELECTOR,
                json!({"nodeId": root, "selector": selector}),
                &session,
            )
            .await
        {
            Ok(node) => node,
            Err(err) => {
                let msg = err.to_string();
                if attempt == 0 && stale_node_error(&msg) {
                    last_stale = msg;
                    tokio::time::sleep(Duration::from_millis(50)).await;
                    continue;
                }
                return Ok(json!({
                    "ok": false,
                    "error": format!("BROWSER_UPLOAD_QUERY_FAILED: {msg}")
                }));
            }
        };
        let node_id = match node.get("nodeId").and_then(|v| v.as_i64()) {
            Some(value) => value,
            None => {
                return Ok(json!({
                    "ok": false,
                    "error": format!("BROWSER_ELEMENT_NOT_FOUND: {selector}"),
                    "code": "BROWSER_ELEMENT_NOT_FOUND"
                }))
            }
        };
        // Resolve fresh and verify the target is a real <input type="file">
        // immediately before assigning files to this exact node.
        let described = match runtime
            .cdp
            .send_session(
                crate::browser::cdp::dom::DESCRIBE_NODE,
                json!({"nodeId": node_id, "depth": 0}),
                &session,
            )
            .await
        {
            Ok(value) => value,
            Err(err) => {
                let msg = err.to_string();
                if attempt == 0 && stale_node_error(&msg) {
                    last_stale = msg;
                    tokio::time::sleep(Duration::from_millis(50)).await;
                    continue;
                }
                return Ok(json!({
                    "ok": false,
                    "error": format!("BROWSER_UPLOAD_DESCRIBE_FAILED: {msg}")
                }));
            }
        };
        match is_file_input_description(&described) {
            Ok(true) => {}
            Ok(false) => {
                return Ok(json!({
                    "ok": false,
                    "error": format!("BROWSER_UPLOAD_INVALID_TARGET: element '{selector}' is not an <input type=\"file\">"),
                    "code": "BROWSER_UPLOAD_INVALID_TARGET"
                }))
            }
            Err(err) => return Ok(json!({"ok": false, "error": err})),
        }
        match runtime
            .cdp
            .send_session(
                "DOM.setFileInputFiles",
                json!({"nodeId": node_id, "files": [canonical_path.clone()]}),
                &session,
            )
            .await
        {
            Ok(_) => {
                return Ok(json!({
                    "ok": true,
                    "text": "File assigned.",
                    "selector": selector,
                    "tab_id": target_id,
                    "node_id": node_id,
                    "attempts": attempt + 1
                }))
            }
            Err(err) => {
                let msg = err.to_string();
                if attempt == 0 && stale_node_error(&msg) {
                    last_stale = msg;
                    tokio::time::sleep(Duration::from_millis(50)).await;
                    continue;
                }
                return Ok(json!({
                    "ok": false,
                    "error": format!("BROWSER_UPLOAD_FAILED: {msg}"),
                    "code": "BROWSER_UPLOAD_FAILED"
                }));
            }
        }
    }
    Ok(json!({
        "ok": false,
        "error": format!("BROWSER_UPLOAD_STALE_NODE: element node remained stale after re-resolving: {last_stale}"),
        "code": "BROWSER_UPLOAD_STALE_NODE"
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn upload_path_validation_rejects_missing_and_directories() {
        assert!(validate_upload_path("").unwrap_err().contains("empty"));
        let tmp = std::env::temp_dir();
        let missing = tmp.join("kryth-missing-upload-file-xyz.txt");
        assert!(validate_upload_path(&missing.to_string_lossy()).is_err());
        let dir = tmp.to_string_lossy().to_string();
        assert!(validate_upload_path(&dir).unwrap_err().contains("not a regular file"));
    }

    #[test]
    fn file_input_description_requires_input_type_file() {
        let good = json!({"node": {"nodeName": "INPUT", "attributes": ["type", "file", "id", "x"]}});
        assert_eq!(is_file_input_description(&good).unwrap(), true);
        let wrong_type = json!({"node": {"nodeName": "INPUT", "attributes": ["type", "text"]}});
        assert_eq!(is_file_input_description(&wrong_type).unwrap(), false);
        let wrong_tag = json!({"node": {"nodeName": "DIV", "attributes": []}});
        assert_eq!(is_file_input_description(&wrong_tag).unwrap(), false);
    }

    #[test]
    fn stale_node_errors_are_recognized() {
        assert!(stale_node_error("CDP error: Could not find node with given id"));
        assert!(stale_node_error("Node is detached from document"));
        assert!(!stale_node_error("Invalid selector syntax"));
    }
}

