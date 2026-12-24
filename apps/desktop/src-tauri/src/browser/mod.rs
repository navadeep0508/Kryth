//! Browser module — Chromium-based native browser for KRYTH right panel.
//!
//! Manages browser instances with Chrome DevTools Protocol (CDP) support.
//! The automation layer (Patchright) attaches to the same browser instance
//! that renders the visible page, ensuring one shared browser.

pub mod cdp;
pub mod actions;
pub mod hybrid;
pub mod picker;
pub mod selector;

#[cfg(test)]
mod integration_tests;

use cdp::{CdpConnection, CdpEventHandler};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;
use std::sync::{Arc, RwLock};
use tauri::Emitter;
use uuid::Uuid;

/// Unique identifier for a browser instance.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Hash)]
pub struct BrowserId(pub String);

impl BrowserId {
    pub fn new() -> Self {
        Self(Uuid::new_v4().to_string())
    }
}

/// Unique identifier for a tab/page within a browser.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Hash)]
pub struct TabId(pub String);

impl TabId {
    pub fn new() -> Self {
        Self(Uuid::new_v4().to_string())
    }
}

/// Information about a browser tab (mirrors one CDP page target).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TabInfo {
    pub tab_id: String,
    pub url: String,
    pub title: String,
    pub active: bool,
    pub favicon: Option<String>,
    /// Monotonic creation order so the tab bar keeps a stable sequence.
    #[serde(default)]
    pub seq: u64,
    /// Loading state owned by Rust/CDP events.
    #[serde(default)]
    pub is_loading: bool,
    #[serde(default)]
    pub can_go_back: bool,
    #[serde(default)]
    pub can_go_forward: bool,
}

/// Navigation target.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct NavigateParams {
    pub browser_id: String,
    pub tab_id: Option<String>,
    pub url: String,
    /// Generation token for active tab validation. Used to prevent stale
    /// commands from executing after a tab switch.
    #[serde(default)]
    pub _generation: Option<u64>,
}

/// Browser action result.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserResult {
    pub ok: bool,
    pub browser_id: Option<String>,
    pub tab_id: Option<String>,
    pub url: Option<String>,
    pub title: Option<String>,
    pub error: Option<String>,
}

/// Configuration for a browser instance.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserConfig {
    pub headless: bool,
    pub cdp_port: Option<u16>,
    pub user_data_dir: Option<String>,
}

impl Default for BrowserConfig {
    fn default() -> Self {
        Self {
            headless: false,
            cdp_port: None,
            user_data_dir: None,
        }
    }
}

/// A managed browser instance (Chromium + CDP).
#[derive(Debug)]
pub struct BrowserInstance {
    pub id: BrowserId,
    pub config: BrowserConfig,
    pub cdp_endpoint: Option<String>,
    pub cdp_ws_url: Option<String>,
    pub tabs: HashMap<String, TabInfo>,
    pub active_tab_id: Option<TabId>,
    pub process_id: Option<u32>,
}

impl BrowserInstance {
    pub fn new(id: BrowserId, config: BrowserConfig) -> Self {
        Self {
            id,
            config,
            cdp_endpoint: None,
            cdp_ws_url: None,
            tabs: HashMap::new(),
            active_tab_id: None,
            process_id: None,
        }
    }

    pub fn cdp_endpoint(&self) -> Option<&str> {
        self.cdp_endpoint.as_deref()
    }

    pub fn cdp_ws_url(&self) -> Option<&str> {
        self.cdp_ws_url.as_deref()
    }

    pub fn active_tab(&self) -> Option<&TabInfo> {
        self.active_tab_id
            .as_ref()
            .and_then(|id| self.tabs.get(&id.0))
    }
}

/// Manages all browser instances.
#[derive(Debug, Default)]
pub struct BrowserManager {
    pub browsers: HashMap<String, BrowserInstance>,
}

impl BrowserManager {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn create_browser(&mut self, config: BrowserConfig) -> BrowserId {
        let id = BrowserId::new();
        let browser = BrowserInstance::new(id.clone(), config);
        self.browsers.insert(id.0.clone(), browser);
        id
    }

    pub fn get_browser(&self, id: &str) -> Option<&BrowserInstance> {
        self.browsers.get(id)
    }

    pub fn get_browser_mut(&mut self, id: &str) -> Option<&mut BrowserInstance> {
        self.browsers.get_mut(id)
    }

    pub fn list_browsers(&self) -> Vec<&BrowserInstance> {
        self.browsers.values().collect()
    }

    pub fn add_tab(&mut self, browser_id: &str, tab: TabInfo) {
        if let Some(browser) = self.browsers.get_mut(browser_id) {
            browser.tabs.insert(tab.tab_id.clone(), tab);
        }
    }

    pub fn set_active_tab(&mut self, browser_id: &str, tab_id: TabId) {
        if let Some(browser) = self.browsers.get_mut(browser_id) {
            for tab in browser.tabs.values_mut() {
                tab.active = false;
            }
            if let Some(tab) = browser.tabs.get_mut(&tab_id.0) {
                tab.active = true;
            }
            browser.active_tab_id = Some(tab_id);
        }
    }

    pub fn remove_tab(&mut self, browser_id: &str, tab_id: &str) {
        if let Some(browser) = self.browsers.get_mut(browser_id) {
            browser.tabs.remove(tab_id);
            if browser.active_tab_id.as_ref().map(|t| t.0.as_str()) == Some(tab_id) {
                browser.active_tab_id = None;
                if let Some((first_id, _)) = browser.tabs.iter().next() {
                    browser.active_tab_id = Some(TabId(first_id.clone()));
                }
            }
        }
    }

    pub fn set_cdp_endpoint(&mut self, browser_id: &str, endpoint: String) {
        if let Some(browser) = self.browsers.get_mut(browser_id) {
            browser.cdp_endpoint = Some(endpoint.clone());
            // Extract WS URL from the version endpoint response
            // The CDP WebSocket URL is typically ws://127.0.0.1:PORT/devtools/browser/<id>
            browser.cdp_ws_url = Some(format!(
                "ws://127.0.0.1:{}/",
                browser.config.cdp_port.unwrap_or(9222)
            ));
        }
    }

    pub fn set_process_id(&mut self, browser_id: &str, pid: u32) {
        if let Some(browser) = self.browsers.get_mut(browser_id) {
            browser.process_id = Some(pid);
        }
    }
}

// ============================================================================
// Shared runtime — the single authoritative browser instance.
// ============================================================================

/// Panel surface rectangle in CSS pixels, relative to the webview viewport.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SurfaceRect {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

/// Arguments for `browser_set_surface`.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SurfaceParams {
    pub browser_id: String,
    pub rect: SurfaceRect,
    pub visible: bool,
    #[serde(default)]
    pub force: bool,
    #[serde(default)]
    pub scale: Option<f64>,
}

/// Payload for the `browser://tabs` event.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TabsPayload {
    pub browser_id: String,
    pub tabs: Vec<TabInfo>,
    pub active_tab_id: Option<String>,
}

/// Payload for the `browser://navigated` event.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct NavigatedPayload {
    pub browser_id: String,
    pub target_id: String,
    pub url: String,
    pub title: String,
}

/// Payload for the `browser://loaded` event.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LoadedPayload {
    pub browser_id: String,
    pub target_id: String,
}

/// Normalized tab snapshot: one authoritative representation for React and
/// the bridge (`browser:tabs-updated` v1).
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BrowserTabSnapshot {
    pub id: String,
    pub url: String,
    pub title: String,
    pub favicon: Option<String>,
    pub is_active: bool,
    pub is_loading: bool,
    pub can_go_back: bool,
    pub can_go_forward: bool,
}

/// Payload for the single normalized `browser:tabs-updated` event.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BrowserTabsUpdatedPayload {
    pub version: u32,
    pub browser_session_id: String,
    pub tabs: Vec<BrowserTabSnapshot>,
    pub active_tab_id: Option<String>,
    /// Generation counter for the active tab. Incremented on every tab switch
    /// so the bridge can detect stale commands during concurrent tab transitions.
    #[serde(default)]
    pub active_generation: u64,
}

/// One child WebView2 pane hosted in the main window: exactly one pane per
/// tab, so every tab renders inside the panel instead of a separate OS window.
///
/// All panes share the same profile directory and browser arguments, which
/// makes WebView2 attach them to the same running browser process (the same
/// CDP endpoint). Handles are stored as `isize` so `BrowserRuntime` stays
/// `Send + Sync` inside `AppState`: the Rust `tauri::Webview` wrapper is
/// kept alive by a boxed raw pointer, while WebView2 itself owns the
/// runtime process.
pub struct PaneHandle {
    /// Boxed raw pointer to the child WebView2 (`*mut tauri::Webview` as `isize`).
    pub ptr: isize,
    /// Unique `Window::add_child` label; released when the pane is closed.
    pub label: String,
    /// Native child window handle used to position the pane synchronously on
    /// the UI thread (`0` when it could not be resolved at creation time).
    pub hwnd: isize,
}

/// Everything that belongs to the one shared WebView2 pane instance.
///
/// Handles are stored as `isize` so the struct stays `Send + Sync` inside
/// `AppState`. Each tab's child WebView2 is created via `Window::add_child`
/// and kept alive by the boxed raw pointer in `panes`.
pub struct BrowserRuntime {
    pub browser_id: String,
    pub cdp: Arc<CdpConnection>,
    pub ws_url: String,
    pub cdp_port: u16,
    pub user_data_dir: PathBuf,
    /// CDP target id -> child WebView2 pane rendering that tab. Keyed by
    /// target id because tab ids ARE CDP target ids everywhere else in the
    /// protocol (registry, events, commands).
    pub panes: std::sync::Mutex<HashMap<String, PaneHandle>>,
    /// Last physical native surface bounds sent to the runtime. Used to avoid
    /// repeated `set_bounds` calls during continuous React resize reports.
    pub last_surface: std::sync::Mutex<Option<(i32, i32, i32, i32, bool)>>,
    /// CDP target id -> tab info (creation order preserved via `seq`).
    pub tabs: Arc<RwLock<HashMap<String, TabInfo>>>,
    /// CDP target id -> flattened session id.
    pub sessions: Arc<RwLock<HashMap<String, String>>>,
    pub active_target: Arc<RwLock<Option<String>>>,
    pub next_seq: Arc<AtomicU64>,
    /// Serializes tab lifecycle commands so rapid clicks cannot race.
    pub tab_lock: tokio::sync::Mutex<()>,
    /// Last emitted normalized snapshot (serialized) to suppress duplicates.
    pub last_tabs_emit: Arc<std::sync::Mutex<Option<String>>>,
    /// Generation counter for active tab changes. Incremented on every tab switch
    /// so the bridge can detect stale commands during concurrent tab transitions.
    pub active_generation: Arc<AtomicU64>,
    /// Interaction ownership state: `"agent"` or `"user"` (when Ask KRYTH picker is active).
    pub interaction_owner: Arc<RwLock<String>>,
}

impl BrowserRuntime {
    pub fn tab_list(&self) -> Vec<TabInfo> {
        let tabs = self.tabs.read().unwrap_or_else(|e| e.into_inner());
        let active = self.active_target.read().unwrap_or_else(|e| e.into_inner());
        let mut list: Vec<TabInfo> = tabs.values().cloned().collect();
        list.sort_by_key(|tab| tab.seq);
        for tab in &mut list {
            tab.active = active.as_deref() == Some(tab.tab_id.as_str());
        }
        list
    }

    pub fn active_target_id(&self) -> Option<String> {
        let tabs = self.tabs.read().unwrap_or_else(|e| e.into_inner());
        let active = self
            .active_target
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .clone();
        if let Some(id) = active {
            if tabs.contains_key(&id) {
                return Some(id);
            }
        }
        let mut list: Vec<&TabInfo> = tabs.values().collect();
        list.sort_by_key(|tab| tab.seq);
        list.first().map(|tab| tab.tab_id.clone())
    }

    pub fn session_for(&self, target_id: &str) -> Option<String> {
        self.sessions
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .get(target_id)
            .cloned()
    }

    /// Session of the active tab, falling back to any attached page session.
    pub fn active_session(&self) -> Option<String> {
        if let Some(target) = self.active_target_id() {
            if let Some(session) = self.session_for(&target) {
                return Some(session);
            }
        }
        let sessions = self.sessions.read().unwrap_or_else(|e| e.into_inner());
        sessions.values().next().cloned()
    }

    /// Resolve a target id from the session it is attached with.
    pub fn target_for_session(&self, session_id: &str) -> Option<String> {
        let sessions = self.sessions.read().unwrap_or_else(|e| e.into_inner());
        sessions
            .iter()
            .find(|(_, sid)| sid.as_str() == session_id)
            .map(|(target, _)| target.clone())
    }
}

/// Publish the current tab list to the UI (used by commands that change the
/// active tab outside the CDP event stream).
pub fn publish_tabs(app: &tauri::AppHandle, runtime: &BrowserRuntime) {
    let generation = runtime.active_generation.load(Ordering::SeqCst);
    emit_tabs(
        app,
        &runtime.browser_id,
        &runtime.tabs,
        &runtime.active_target,
        &runtime.last_tabs_emit,
        generation,
    );
}

fn emit_tabs(
    app: &tauri::AppHandle,
    browser_id: &str,
    tabs: &Arc<RwLock<HashMap<String, TabInfo>>>,
    active: &Arc<RwLock<Option<String>>>,
    last_emit: &Arc<std::sync::Mutex<Option<String>>>,
    generation: u64,
) {
    let map = tabs.read().unwrap_or_else(|e| e.into_inner());
    let active_id = active.read().unwrap_or_else(|e| e.into_inner()).clone();
    let mut list: Vec<TabInfo> = map.values().cloned().collect();
    list.sort_by_key(|tab| tab.seq);
    drop(map);
    let snapshots: Vec<BrowserTabSnapshot> = list
        .iter()
        .map(|tab| BrowserTabSnapshot {
            id: tab.tab_id.clone(),
            url: tab.url.clone(),
            title: tab.title.clone(),
            favicon: tab.favicon.clone(),
            is_active: active_id.as_deref() == Some(tab.tab_id.as_str()),
            is_loading: tab.is_loading,
            can_go_back: tab.can_go_back,
            can_go_forward: tab.can_go_forward,
        })
        .collect();
    let payload = BrowserTabsUpdatedPayload {
        version: 1,
        browser_session_id: browser_id.to_string(),
        tabs: snapshots,
        active_tab_id: active_id,
        active_generation: generation,
    };
    let serialized = serde_json::to_string(&payload).unwrap_or_default();
    if let Ok(mut last) = last_emit.lock() {
        if last.as_deref() == Some(serialized.as_str()) {
            return;
        }
        *last = Some(serialized);
    }
    let _ = app.emit("browser:tabs-updated", payload);
}

/// Refresh title, URL and history availability for one tab from the live page
/// and emit the normalized snapshot.
pub async fn refresh_tab_meta(
    app: &tauri::AppHandle,
    browser_id: &str,
    cdp: &Arc<CdpConnection>,
    tabs: &Arc<RwLock<HashMap<String, TabInfo>>>,
    active: &Arc<RwLock<Option<String>>>,
    active_generation: &Arc<AtomicU64>,
    last_emit: &Arc<std::sync::Mutex<Option<String>>>,
    target_id: &str,
    session: &str,
) {
    let mut url = String::new();
    let mut title = String::new();
    if let Ok(result) = cdp
        .send_session(
            cdp::runtime::EVALUATE,
            serde_json::json!({
                "expression": "({ url: location.href || '', title: document.title || '' })",
                "returnByValue": true,
            }),
            session,
        )
        .await
    {
        if let Some(value) = result.get("result").and_then(|r| r.get("value")) {
            url = value.get("url").and_then(|v| v.as_str()).unwrap_or("").to_string();
            title = value.get("title").and_then(|v| v.as_str()).unwrap_or("").to_string();
        }
    }
    let mut can_back = false;
    let mut can_forward = false;
    if let Ok(history) = cdp
        .send_session(
            cdp::page::GET_NAVIGATION_HISTORY,
            serde_json::json!({}),
            session,
        )
        .await
    {
        let current = history.get("currentIndex").and_then(|v| v.as_i64()).unwrap_or(0);
        let total = history
            .get("entries")
            .and_then(|v| v.as_array())
            .map(|entries| entries.len() as i64)
            .unwrap_or(0);
        can_back = current > 0;
        can_forward = current >= 0 && current + 1 < total;
    }
    if let Some(tab) = tabs
        .write()
        .unwrap_or_else(|e| e.into_inner())
        .get_mut(target_id)
    {
        if !url.is_empty() {
            tab.url = url;
        }
        if !title.is_empty() {
            tab.title = title;
        }
        tab.can_go_back = can_back;
        tab.can_go_forward = can_forward;
    }
    emit_tabs(app, browser_id, tabs, active, last_emit, active_generation.load(Ordering::SeqCst));
}

/// Build the CDP event handler that keeps the tab registry and the UI in sync.
pub fn build_event_handler(
    app: tauri::AppHandle,
    browser_id: String,
    cdp: Arc<CdpConnection>,
    tabs: Arc<RwLock<HashMap<String, TabInfo>>>,
    sessions: Arc<RwLock<HashMap<String, String>>>,
    active: Arc<RwLock<Option<String>>>,
    active_generation: Arc<AtomicU64>,
    next_seq: Arc<AtomicU64>,
    last_emit: Arc<std::sync::Mutex<Option<String>>>,
) -> CdpEventHandler {
    Arc::new(move |method, params, session| {
        use cdp::{page, target};

        let upsert_page = |info: &serde_json::Value,
                           session_id: Option<&str>,
                           tabs: &Arc<RwLock<HashMap<String, TabInfo>>>,
                           sessions: &Arc<RwLock<HashMap<String, String>>>,
                           active: &Arc<RwLock<Option<String>>>,
                           active_generation: &Arc<AtomicU64>| {
            let Some(target_id) = info.get("targetId").and_then(|v| v.as_str()) else {
                return;
            };
            if info.get("type").and_then(|v| v.as_str()) != Some("page") {
                return;
            }
            let url = info
                .get("url")
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();
            let title = info
                .get("title")
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();

            {
                let mut tabs = tabs.write().unwrap_or_else(|e| e.into_inner());
                match tabs.get_mut(target_id) {
                    Some(existing) => {
                        existing.url = url;
                        existing.title = title;
                    }
                    None => {
                        tabs.insert(
                            target_id.to_string(),
                            TabInfo {
                                tab_id: target_id.to_string(),
                                url: url.clone(),
                                title,
                                active: false,
                                favicon: None,
                                seq: next_seq.fetch_add(1, Ordering::SeqCst),
                                is_loading: !url.is_empty() && url != "about:blank",
                                can_go_back: false,
                                can_go_forward: false,
                            },
                        );
                    }
                }
            }
            if let Some(sid) = session_id {
                sessions
                    .write()
                    .unwrap_or_else(|e| e.into_inner())
                    .insert(target_id.to_string(), sid.to_string());
            }
            {
                let mut active = active.write().unwrap_or_else(|e| e.into_inner());
                if active.is_none() {
                    *active = Some(target_id.to_string());
                    active_generation.fetch_add(1, Ordering::SeqCst);
                }
            }
        };

        match method {
            target::ATTACHED_EVENT => {
                let info = params.get("targetInfo").cloned().unwrap_or_default();
                let session_id = params.get("sessionId").and_then(|v| v.as_str());
                let is_page = info.get("type").and_then(|v| v.as_str()) == Some("page");
                // Check if this target was explicitly attached (user switched to it)
                let is_attached = info.get("attached").and_then(|v| v.as_bool()).unwrap_or(false);
                // Extract target_id before upsert_page consumes it
                let target_id = info.get("targetId").and_then(|v| v.as_str()).map(|s| s.to_string());
                upsert_page(&info, session_id, &tabs, &sessions, &active, &active_generation);
                // Only page targets may become the active tab (never service workers, iframes, etc.).
                if is_page && is_attached {
                    if let Some(tid) = target_id {
                        let exists = tabs.read().unwrap_or_else(|e| e.into_inner()).contains_key(&tid);
                        if exists {
                            let mut active = active.write().unwrap_or_else(|e| e.into_inner());
                            *active = Some(tid);
                            active_generation.fetch_add(1, Ordering::SeqCst);
                        }
                    }
                }
                if info.get("type").and_then(|v| v.as_str()) == Some("page") {
                    if let Some(sid) = session_id {
                        let cdp = Arc::clone(&cdp);
                        let sid = sid.to_string();
                        tokio::spawn(async move {
                            let _ = cdp
                                .send_session(page::ENABLE, serde_json::json!({}), &sid)
                                .await;
                            // Install persistent Shadow DOM + iframe-aware DOM extractor
                            // for all future documents in this page target.
                            let _ = cdp
                                .send_session(
                                    page::ADD_SCRIPT_TO_EVALUATE_ON_NEW_DOCUMENT,
                                    serde_json::json!({ "source": hybrid::DOM_EXTRACTOR_SCRIPT }),
                                    &sid,
                                )
                                .await;
                        });
                    }
                }
                let generation = active_generation.load(Ordering::SeqCst);
                emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
            }
            target::CREATED_EVENT => {
                let info = params.get("targetInfo").cloned().unwrap_or_default();
                upsert_page(&info, None, &tabs, &sessions, &active, &active_generation);
                let generation = active_generation.load(Ordering::SeqCst);
                emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
            }
            target::INFO_CHANGED_EVENT => {
                let info = params.get("targetInfo").cloned().unwrap_or_default();
                let target_id = info.get("targetId").and_then(|v| v.as_str()).unwrap_or("");
                let is_page = info.get("type").and_then(|v| v.as_str()) == Some("page");
                if is_page {
                    let mut changed = false;
                    let mut url = String::new();
                    let mut title = String::new();
                    {
                        let mut tabs = tabs.write().unwrap_or_else(|e| e.into_inner());
                        if let Some(tab) = tabs.get_mut(target_id) {
                            let new_url =
                                info.get("url").and_then(|v| v.as_str()).unwrap_or_default();
                            let new_title = info
                                .get("title")
                                .and_then(|v| v.as_str())
                                .unwrap_or_default();
                            if tab.url != new_url || tab.title != new_title {
                                changed = true;
                                url = new_url.to_string();
                                title = new_title.to_string();
                                tab.url = url.clone();
                                tab.title = title.clone();
                            }
                        }
                    }
                    if changed {
                        let generation = active_generation.load(Ordering::SeqCst);
                        emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
                        let is_active = active
                            .read()
                            .ok()
                            .and_then(|g| g.clone())
                            .map(|id| id == target_id)
                            .unwrap_or(false);
                        if is_active && !url.is_empty() {
                            let _ = app.emit(
                                "browser://navigated",
                                NavigatedPayload {
                                    browser_id: browser_id.clone(),
                                    target_id: target_id.to_string(),
                                    url,
                                    title,
                                },
                            );
                        }
                    }
                }
            }
            target::DESTROYED_EVENT => {
                let target_id = params
                    .get("targetId")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default()
                    .to_string();
                tabs.write()
                    .unwrap_or_else(|e| e.into_inner())
                    .remove(&target_id);
                sessions
                    .write()
                    .unwrap_or_else(|e| e.into_inner())
                    .remove(&target_id);
                {
                    let mut active = active.write().unwrap_or_else(|e| e.into_inner());
                    if active.as_deref() == Some(target_id.as_str()) {
                        let mut remaining: Vec<(u64, String)> = tabs
                            .read()
                            .unwrap_or_else(|e| e.into_inner())
                            .values()
                            .map(|tab| (tab.seq, tab.tab_id.clone()))
                            .collect();
                        remaining.sort();
                        *active = remaining.first().map(|(_, id)| id.clone());
                        active_generation.fetch_add(1, Ordering::SeqCst);
                    }
                }
                let generation = active_generation.load(Ordering::SeqCst);
                emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
            }
            target::DETACHED_EVENT => {
                // CDP omits `targetId` on detachedFromTarget for flattened
                // sessions; resolve it from the session id in that case.
                let target_id = params
                    .get("targetId")
                    .and_then(|v| v.as_str())
                    .map(|s| s.to_string())
                    .or_else(|| {
                        params
                            .get("sessionId")
                            .and_then(|v| v.as_str())
                            .and_then(|sid| target_for_session(&sessions, sid))
                    });
                if let Some(target_id) = target_id {
                    sessions
                        .write()
                        .unwrap_or_else(|e| e.into_inner())
                        .remove(&target_id);
                }
            }
            target::CRASHED_EVENT => {
                let generation = active_generation.load(Ordering::SeqCst);
                emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
            }
            page::FRAME_NAVIGATED => {
                let frame = params.get("frame").cloned().unwrap_or_default();
                let is_main = frame.get("parentId").is_none();
                if !is_main {
                    return;
                }
                let Some(sid) = session else { return };
                let Some(target_id) = target_for_session(&sessions, sid) else {
                    return;
                };
                let url = frame
                    .get("url")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default()
                    .to_string();
                if url.is_empty() {
                    return;
                }
                if let Some(tab) = tabs
                    .write()
                    .unwrap_or_else(|e| e.into_inner())
                    .get_mut(&target_id)
                {
                    tab.url = url.clone();
                    tab.is_loading = true;
                }
                let generation = active_generation.load(Ordering::SeqCst);
                emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
                // Refresh title, URL and history availability shortly after
                // the navigation commits so back/forward are accurate.
                let app2 = app.clone();
                let browser_id2 = browser_id.clone();
                let target_id2 = target_id.clone();
                let sid2 = sid.to_string();
                let cdp2 = Arc::clone(&cdp);
                let tabs2 = Arc::clone(&tabs);
                let active2 = Arc::clone(&active);
                let active_gen2 = Arc::clone(&active_generation);
                let last2 = Arc::clone(&last_emit);
                tokio::spawn(async move {
                    tokio::time::sleep(Duration::from_millis(150)).await;
                    refresh_tab_meta(
                        &app2,
                        &browser_id2,
                        &cdp2,
                        &tabs2,
                        &active2,
                        &active_gen2,
                        &last2,
                        &target_id2,
                        &sid2,
                    )
                    .await;
                });
            }
            page::LOAD_EVENT_FIRED => {
                if let Some(sid) = session {
                    if let Some(target_id) = target_for_session(&sessions, sid) {
                        if let Some(tab) = tabs
                            .write()
                            .unwrap_or_else(|e| e.into_inner())
                            .get_mut(&target_id)
                        {
                            tab.is_loading = false;
                        }
                        let generation = active_generation.load(Ordering::SeqCst);
                        emit_tabs(&app, &browser_id, &tabs, &active, &last_emit, generation);
                        let _ = app.emit(
                            "browser://loaded",
                            LoadedPayload {
                                browser_id: browser_id.clone(),
                                target_id: target_id.clone(),
                            },
                        );
                        let app2 = app.clone();
                        let browser_id2 = browser_id.clone();
                        let sid2 = sid.to_string();
                        let cdp2 = Arc::clone(&cdp);
                        let tabs2 = Arc::clone(&tabs);
                        let active2 = Arc::clone(&active);
                        let active_gen2 = Arc::clone(&active_generation);
                        let last2 = Arc::clone(&last_emit);
                        tokio::spawn(async move {
                            tokio::time::sleep(Duration::from_millis(80)).await;
                            refresh_tab_meta(
                                &app2,
                                &browser_id2,
                                &cdp2,
                                &tabs2,
                                &active2,
                                &active_gen2,
                                &last2,
                                &target_id,
                                &sid2,
                            )
                            .await;
                        });
                    }
                }
            }
            _ => {}
        }
    })
}

fn target_for_session(
    sessions: &Arc<RwLock<HashMap<String, String>>>,
    session_id: &str,
) -> Option<String> {
    let sessions = sessions.read().unwrap_or_else(|e| e.into_inner());
    sessions
        .iter()
        .find(|(_, sid)| sid.as_str() == session_id)
        .map(|(target, _)| target.clone())
}
