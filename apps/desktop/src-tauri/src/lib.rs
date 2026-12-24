pub mod attachments;
pub mod bridge;
pub mod browser;
pub mod clipboard;
pub mod git;
pub mod hub;
pub mod runtimes;
pub mod sidecar;
pub mod terminal;
pub mod workspace;

use attachments::AttachmentManager;
use bridge::{BridgeCommand, BridgeConnectionManager, BridgeTransportMessage};
use browser::{
    BrowserConfig, BrowserResult, BrowserRuntime, NavigateParams, PaneHandle, SurfaceParams,
    TabInfo,
};
use git::GitStatusSummary;
use hub::{
    hub_approve_installation, hub_cancel_installation, hub_create_installation, hub_fetch_catalog,
    hub_fetch_registry, hub_fetch_registry_detail, hub_list_installations, hub_retry_installation,
    hub_rollback_installation, hub_update_installation,
};
use runtimes::{
    runtimes_bin_paths, runtimes_detect, runtimes_env_vars, runtimes_health_check,
    runtimes_install, runtimes_list_installed, runtimes_list_manifest, runtimes_remove,
};
use serde::Serialize;
use sidecar::{BridgeInfo, DiscoveryFile, SidecarManager};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;
use tauri::Emitter;
use tauri::{ipc::Channel, AppHandle, Manager, State, Webview, WebviewUrl};
use tauri_plugin_dialog::DialogExt;
use terminal::TerminalManager;
use tokio::sync::Mutex;
use workspace::{FileEntry, SearchMatch, TestRunResult};

fn clean_path_string(path: &Path) -> String {
    let raw = path.to_string_lossy().to_string();
    raw.strip_prefix(r"\\?\").unwrap_or(&raw).to_string()
}

/// Walk up from `start_dir` looking for a git root, then a KRYTH workspace (`.kryth`).
/// Git roots take priority so runtime `.kryth` state folders nested in a repo do
/// not shadow the repository root.
fn find_workspace_ancestor(start_dir: &Path) -> Option<PathBuf> {
    let start = start_dir.canonicalize().ok()?;
    for marker in [".git", ".kryth"] {
        let mut dir = start.clone();
        loop {
            if dir.join(marker).exists() {
                return Some(dir);
            }
            if !dir.pop() {
                break;
            }
        }
    }
    None
}

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
        .filter(|p| p.is_dir())
}

/// Resolve the default workspace directory.
///
/// Priority:
/// 1. `KRYTH_WORKSPACE_ROOT` environment variable (explicit user override)
/// 2. Walk up from `current_dir()` looking for `.kryth` or `.git`
/// 3. Fall back to the user's home directory, then `current_dir()`
fn detect_workspace_root_path() -> PathBuf {
    if let Ok(root) = std::env::var("KRYTH_WORKSPACE_ROOT") {
        let trimmed = root.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    if let Some(found) = find_workspace_ancestor(&cwd) {
        return found;
    }
    let canonical = cwd.canonicalize().unwrap_or(cwd);
    if let Some(home) = home_dir() {
        return home;
    }
    canonical
}

/// Auto-detect the workspace root.
fn detect_workspace_root() -> String {
    clean_path_string(&detect_workspace_root_path())
}

pub struct AppState {
    pub startup_started: std::time::Instant,
    pub startup_trace_id: String,
    pub bridge_lifecycle: Mutex<()>,
    pub bridge_pid: Mutex<Option<u32>>,
    pub data_root: Mutex<Option<String>>,
    pub cwd: Mutex<Option<String>>,
    pub bridge_connection: BridgeConnectionManager,
    pub bridge_watchdog: Mutex<Option<tokio::task::JoinHandle<()>>>,
    pub bridge_watchdog_cancelled: Mutex<Option<Arc<AtomicBool>>>,
    pub terminal_manager: TerminalManager,
    /// The single shared Edge instance (launch, CDP, native embedding).
    pub browser_runtime: std::sync::RwLock<Option<Arc<BrowserRuntime>>>,
    /// Serializes `browser_create` so concurrent callers never launch two
    /// Edge instances (React strict-mode double effects, rapid re-clicks).
    pub browser_create_lock: Mutex<()>,
    /// Serializes `browser_set_surface` so concurrent surface reports cannot
    /// create two containers (which would make `SetParent` race and fail).
    pub browser_surface_lock: Mutex<()>,
    /// Scoped native attachment handles and temporary staging files.
    pub attachments: AttachmentManager,
}

impl Default for AppState {
    fn default() -> Self {
        let trace_id = uuid::Uuid::new_v4().simple().to_string();
        Self {
            startup_started: std::time::Instant::now(),
            startup_trace_id: trace_id[..12].to_string(),
            bridge_lifecycle: Mutex::new(()),
            bridge_pid: Mutex::new(None),
            data_root: Mutex::new(None),
            cwd: Mutex::new(None),
            bridge_connection: BridgeConnectionManager::default(),
            bridge_watchdog: Mutex::new(None),
            bridge_watchdog_cancelled: Mutex::new(None),
            terminal_manager: TerminalManager::default(),
            browser_runtime: std::sync::RwLock::new(None),
            browser_create_lock: Mutex::new(()),
            browser_surface_lock: Mutex::new(()),
            attachments: AttachmentManager::default(),
        }
    }
}

#[tauri::command]
fn record_startup_milestone(
    milestone: String,
    detail: Option<String>,
    state: State<'_, Arc<AppState>>,
) -> u64 {
    let elapsed = state.startup_started.elapsed().as_millis() as u64;
    let detail_str = detail.unwrap_or_default();
    tracing::info!(
        "startup.milestone trace_id={} milestone={} elapsed_ms={} detail={}",
        state.startup_trace_id,
        milestone,
        elapsed,
        detail_str
    );
    elapsed
}

#[derive(Serialize)]
pub struct BridgeStatus {
    pub running: bool,
    pub pid: Option<u32>,
    pub discovery: Option<BridgeInfo>,
}

async fn cancel_watchdog(state: &AppState) {
    if let Some(flag) = state.bridge_watchdog_cancelled.lock().await.take() {
        flag.store(true, Ordering::SeqCst);
    }
    if let Some(handle) = state.bridge_watchdog.lock().await.take() {
        handle.abort();
    }
}

async fn stop_bridge_inner(state: Arc<AppState>) -> Result<(), String> {
    if let Some(handle) = state.bridge_watchdog.lock().await.take() {
        handle.abort();
    }
    // Ask the Python sidecar to shut down gracefully first so Agent.__aexit__
    // runs and ConPTY terminals, LSP servers and MCP servers are stopped. Only
    // force-kill if it does not exit within the grace window.
    let pid = *state.bridge_pid.lock().await;
    if let Some(pid) = pid {
        if SidecarManager::is_process_alive(pid) {
            let sent = state
                .bridge_connection
                .send(BridgeCommand {
                    kind: "shutdown".to_string(),
                    id: None,
                    payload: None,
                })
                .await
                .is_ok();
            if sent {
                for _ in 0..30 {
                    if !SidecarManager::is_process_alive(pid) {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(100)).await;
                }
            }
        }
    }
    state.bridge_connection.disconnect().await;
    let pid = state.bridge_pid.lock().await.take();
    *state.cwd.lock().await = None;
    let root = state.data_root.lock().await.take();
    let stop_result = if let Some(pid) = pid {
        if SidecarManager::is_process_alive(pid) {
            SidecarManager::stop(pid).await
        } else {
            Ok(())
        }
    } else {
        Ok(())
    };
    if let Some(data_root) = root.as_deref() {
        sidecar::cleanup_discovery(data_root);
    }
    stop_result
}

#[tauri::command]
async fn get_default_workspace() -> Result<String, String> {
    Ok(detect_workspace_root())
}

#[tauri::command]
async fn start_bridge(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    cwd: Option<String>,
) -> Result<BridgeInfo, String> {
    let _lifecycle = state.bridge_lifecycle.lock().await;
    let target_cwd = cwd.unwrap_or_default();
    start_bridge_inner(&app, state.inner().clone(), target_cwd).await
}

async fn start_bridge_inner(
    app: &AppHandle,
    state: Arc<AppState>,
    cwd: String,
) -> Result<BridgeInfo, String> {
    let bridge_started = std::time::Instant::now();
    // Resolve cwd: if none/empty or invalid (e.g. fresh install with no repo
    // open yet), auto-detect the workspace root by walking up for `.kryth` or
    // `.git`, then fall back to the home directory.
    let requested = cwd.trim();
    let default_root = detect_workspace_root_path();
    let cwd_path = if requested.is_empty() {
        default_root.clone()
    } else {
        let requested_path = Path::new(requested);
        match requested_path.canonicalize() {
            Ok(canon) if canon.is_dir() => match find_workspace_ancestor(&canon) {
                Some(ancestor) if ancestor != canon => {
                    tracing::warn!(
                        "cwd '{}' is inside a repository, using workspace root '{}'",
                        canon.display(),
                        ancestor.display()
                    );
                    ancestor
                }
                _ => canon,
            },
            _ => find_workspace_ancestor(requested_path).unwrap_or(default_root),
        }
    };
    if !cwd_path.is_dir() {
        std::fs::create_dir_all(&cwd_path)
            .map_err(|e| format!("Cannot create working directory: {e}"))?;
    }
    let cwd_raw = cwd_path.to_string_lossy().to_string();
    let cwd_str = cwd_raw
        .strip_prefix(r"\\?\")
        .unwrap_or(&cwd_raw)
        .to_string();
    let data_root_raw = app
        .path()
        .app_local_data_dir()
        .map_err(|error| format!("Cannot resolve application data directory: {error}"))?
        .to_string_lossy()
        .to_string();
    let data_root = data_root_raw
        .strip_prefix(r"\\?\")
        .unwrap_or(&data_root_raw)
        .to_string();

    let existing_pid = *state.bridge_pid.lock().await;
    let existing_root = state.data_root.lock().await.clone();
    let existing_cwd = state.cwd.lock().await.clone();

    if let Some(pid) = existing_pid {
        if SidecarManager::is_process_alive(pid)
            && existing_cwd.as_deref() == Some(cwd_str.as_str())
        {
            if let Some(root) = existing_root.as_deref() {
                if let Ok(disc) = sidecar::read_discovery(root) {
                    if matches!(SidecarManager::check_health(&disc).await, Ok(true)) {
                        return Ok(BridgeInfo::from(&disc));
                    }
                }
            }
        }
        // Existing bridge is dead, unhealthy, or for a different workspace: clean up before starting.
        let _ = stop_bridge_inner(state.clone()).await;
    }

    let (pid, discovery) = {
        let mut last_err: Option<String> = None;
        let mut attempt: u32 = 0;
        let mut result: Option<(u32, DiscoveryFile)> = None;
        loop {
            if attempt >= 3 {
                break;
            }
            attempt += 1;
            match SidecarManager::start(app, &cwd_str, &data_root).await {
                Ok(res) => {
                    result = Some(res);
                    break;
                }
                Err(err) => {
                    last_err = Some(err.clone());
                    tracing::warn!("start_bridge attempt {attempt}/3 failed: {err}");
                    if attempt < 3 {
                        let delay = sidecar::respawn_backoff_seconds(attempt);
                        tokio::time::sleep(Duration::from_secs(delay)).await;
                        // Clean up any stale state before retrying
                        let _ = stop_bridge_inner(state.clone()).await;
                        sidecar::cleanup_discovery(&data_root);
                    }
                }
            }
        }
        match result {
            Some(res) => res,
            None => {
                let err =
                    last_err.unwrap_or_else(|| "start_bridge failed after 3 attempts".to_string());
                tracing::error!("start_bridge failed after 3 attempts: {err}");
                return Err(err);
            }
        }
    };
    tracing::info!(
        "start_bridge ready pid={} port={} epoch={} elapsed_ms={}",
        pid,
        discovery.port,
        discovery.service_epoch,
        bridge_started.elapsed().as_millis()
    );
    *state.bridge_pid.lock().await = Some(pid);
    *state.data_root.lock().await = Some(data_root);
    *state.cwd.lock().await = Some(cwd_str.clone());

    if let Some(previous_watchdog) = state.bridge_watchdog.lock().await.take() {
        previous_watchdog.abort();
    }

    // Best-effort sidecar watchdog: periodically health-check the Python bridge
    // and respawn it (emitting `bridge-recovered`) if it dies or remains unresponsive.
    let watchdog_app = app.clone();
    let watchdog_state = state.clone();
    let watchdog_cwd = cwd_str.clone();
    let watched_pid = pid;
    let handle = tokio::spawn(async move {
        let mut consecutive_unresponsive: u32 = 0;
        let mut respawn_attempts: u32 = 0;
        loop {
            tokio::time::sleep(Duration::from_secs(5)).await;
            let current_pid = *watchdog_state.bridge_pid.lock().await;
            if current_pid != Some(watched_pid) {
                break;
            }
            let alive = SidecarManager::is_process_alive(watched_pid);
            let root = watchdog_state.data_root.lock().await.clone();
            let healthy = if alive {
                if let Some(root) = root.as_deref() {
                    match sidecar::read_discovery(root) {
                        Ok(disc) => SidecarManager::check_health(&disc).await.unwrap_or(false),
                        Err(_) => false,
                    }
                } else {
                    false
                }
            } else {
                false
            };

            if healthy {
                consecutive_unresponsive = 0;
                respawn_attempts = 0;
                continue;
            }

            if alive {
                consecutive_unresponsive += 1;
                if !sidecar::should_trigger_watchdog_respawn(
                    alive,
                    healthy,
                    consecutive_unresponsive,
                ) {
                    tracing::warn!(
                        "Sidecar watchdog: /health unresponsive while pid {} alive ({}/3)",
                        watched_pid,
                        consecutive_unresponsive
                    );
                    continue;
                }
            }

            if !sidecar::should_retry_respawn(respawn_attempts, 5) {
                tracing::error!("Sidecar watchdog: max retries reached, giving up");
                let _ = watchdog_app.emit("bridge-fatal", Some(watched_pid));
                break;
            }

            respawn_attempts += 1;
            let delay = sidecar::respawn_backoff_seconds(respawn_attempts);
            tracing::warn!(
                "Sidecar watchdog: bridge unhealthy (pid={}, alive={}), retry {} after {}s",
                watched_pid,
                alive,
                respawn_attempts,
                delay
            );
            let _ = watchdog_app.emit("bridge-unhealthy", Some(watched_pid));
            tokio::time::sleep(Duration::from_secs(delay)).await;

            // Re-verify before killing: another lifecycle operation may have already
            // replaced the sidecar, or a temporarily busy bridge may have recovered.
            if *watchdog_state.bridge_pid.lock().await != Some(watched_pid) {
                break;
            }
            if SidecarManager::is_process_alive(watched_pid) {
                if let Some(root) = root.as_deref() {
                    if let Ok(disc) = sidecar::read_discovery(root) {
                        if matches!(SidecarManager::check_health(&disc).await, Ok(true)) {
                            tracing::info!(
                                "Sidecar watchdog: pid {} recovered before respawn",
                                watched_pid
                            );
                            consecutive_unresponsive = 0;
                            respawn_attempts = 0;
                            continue;
                        }
                    }
                }
            }

            let app = watchdog_app.clone();
            let state = watchdog_state.clone();
            let cwd = watchdog_cwd.clone();
            let cancelled = Arc::new(AtomicBool::new(false));
            *watchdog_state.bridge_watchdog_cancelled.lock().await = Some(Arc::clone(&cancelled));
            std::thread::spawn(move || {
                tauri::async_runtime::block_on(async move {
                    let mut current_attempt = respawn_attempts;
                    loop {
                        if cancelled.load(Ordering::SeqCst) {
                            return;
                        }
                        let _lifecycle = state.bridge_lifecycle.lock().await;
                        if cancelled.load(Ordering::SeqCst) {
                            return;
                        }
                        let pid_now = *state.bridge_pid.lock().await;
                        if pid_now != Some(watched_pid) {
                            return;
                        }
                        let _ = stop_bridge_inner(state.clone()).await;
                        match start_bridge_inner(&app, state.clone(), cwd.clone()).await {
                            Ok(info) => {
                                let _ = app.emit("bridge-recovered", info);
                                tracing::info!("Sidecar watchdog: bridge respawned");
                                return;
                            }
                            Err(err) => {
                                tracing::error!(
                                    "Sidecar watchdog: respawn attempt {} failed: {}",
                                    current_attempt,
                                    err
                                );
                            }
                        }
                        drop(_lifecycle);
                        if !sidecar::should_retry_respawn(current_attempt, 5) {
                            tracing::error!("Sidecar watchdog: max retries reached, giving up");
                            let _ = app.emit("bridge-fatal", Some(watched_pid));
                            return;
                        }
                        current_attempt += 1;
                        let retry_delay = sidecar::respawn_backoff_seconds(current_attempt);
                        for _ in 0..(retry_delay * 4) {
                            if cancelled.load(Ordering::SeqCst) {
                                return;
                            }
                            tokio::time::sleep(Duration::from_millis(250)).await;
                        }
                    }
                });
            });
            break;
        }
    });
    *state.bridge_watchdog.lock().await = Some(handle);

    Ok(BridgeInfo::from(&discovery))
}

#[tauri::command]
async fn stop_bridge(state: State<'_, Arc<AppState>>) -> Result<(), String> {
    let _lifecycle = state.bridge_lifecycle.lock().await;
    cancel_watchdog(state.inner()).await;
    stop_bridge_inner(state.inner().clone()).await
}

#[tauri::command]
async fn restart_bridge(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    cwd: Option<String>,
) -> Result<BridgeInfo, String> {
    let _lifecycle = state.bridge_lifecycle.lock().await;
    cancel_watchdog(state.inner()).await;
    let target_cwd = match cwd {
        Some(path) if !path.is_empty() => path,
        _ => state.cwd.lock().await.clone().unwrap_or_default(),
    };
    stop_bridge_inner(state.inner().clone()).await?;
    start_bridge_inner(&app, state.inner().clone(), target_cwd).await
}

#[tauri::command]
async fn get_bridge_status(state: State<'_, Arc<AppState>>) -> Result<BridgeStatus, String> {
    let pid = *state.bridge_pid.lock().await;
    let running = pid.map(SidecarManager::is_process_alive).unwrap_or(false);
    let root = state.data_root.lock().await.clone();
    let discovery = if running {
        root.as_deref()
            .and_then(|data_root| sidecar::read_discovery(data_root).ok())
            .as_ref()
            .map(BridgeInfo::from)
    } else {
        None
    };
    Ok(BridgeStatus {
        running,
        pid: if running { pid } else { None },
        discovery,
    })
}

#[tauri::command]
async fn bridge_connect(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    events: Channel<BridgeTransportMessage>,
) -> Result<(), String> {
    let pid = *state.bridge_pid.lock().await;
    if !pid.map(SidecarManager::is_process_alive).unwrap_or(false) {
        return Err("KRYTH bridge is not running".to_string());
    }
    let data_root = state
        .data_root
        .lock()
        .await
        .clone()
        .ok_or_else(|| "KRYTH bridge has not been started".to_string())?;
    let res = state
        .bridge_connection
        .connect(&data_root, events, app, state.inner().clone())
        .await;
    match &res {
        Ok(()) => tracing::info!("bridge_connect established native WebSocket transport"),
        Err(err) => tracing::error!("bridge_connect failed: {}", err),
    }
    res
}

#[tauri::command]
async fn bridge_send(
    state: State<'_, Arc<AppState>>,
    request: BridgeCommand,
) -> Result<(), String> {
    state.bridge_connection.send(request).await
}

#[tauri::command]
async fn bridge_disconnect(state: State<'_, Arc<AppState>>) -> Result<(), String> {
    state.bridge_connection.disconnect().await;
    Ok(())
}

async fn run_blocking<T, F>(label: &'static str, f: F) -> Result<T, String>
where
    T: Send + 'static,
    F: FnOnce() -> Result<T, String> + Send + 'static,
{
    tokio::task::spawn_blocking(f)
        .await
        .map_err(|e| format!("{label} failed: {e}"))?
}

#[tauri::command]
async fn workspace_list_dir(
    workspace_root: String,
    dir_path: Option<String>,
) -> Result<Vec<FileEntry>, String> {
    run_blocking("workspace_list_dir", move || {
        workspace::list_directory(&workspace_root, dir_path.as_deref())
    })
    .await
}

#[tauri::command]
async fn workspace_read_file(workspace_root: String, file_path: String) -> Result<String, String> {
    run_blocking("workspace_read_file", move || {
        workspace::read_workspace_file(&workspace_root, &file_path)
    })
    .await
}

#[tauri::command]
async fn workspace_read_file_base64(
    workspace_root: String,
    file_path: String,
) -> Result<String, String> {
    run_blocking("workspace_read_file_base64", move || {
        let resolved = workspace::resolve_workspace_path(&workspace_root, &file_path)?;
        let metadata =
            std::fs::metadata(&resolved).map_err(|e| format!("Cannot read file: {}", e))?;
        if metadata.len() > 30 * 1024 * 1024 {
            return Err("File is too large to read as base64".to_string());
        }
        let bytes = std::fs::read(&resolved).map_err(|e| format!("Cannot read file: {}", e))?;
        use base64::Engine as _;
        Ok(base64::engine::general_purpose::STANDARD.encode(bytes))
    })
    .await
}

#[tauri::command]
async fn workspace_write_file(
    workspace_root: String,
    file_path: String,
    expected_content: String,
    content: String,
) -> Result<(), String> {
    run_blocking("workspace_write_file", move || {
        workspace::write_workspace_file(&workspace_root, &file_path, &expected_content, &content)
    })
    .await
}

#[tauri::command]
async fn workspace_create_file(
    workspace_root: String,
    file_path: String,
) -> Result<String, String> {
    run_blocking("workspace_create_file", move || {
        workspace::create_workspace_file(&workspace_root, &file_path)
    })
    .await
}

#[tauri::command]
async fn workspace_create_dir(workspace_root: String, dir_path: String) -> Result<String, String> {
    run_blocking("workspace_create_dir", move || {
        workspace::create_workspace_dir(&workspace_root, &dir_path)
    })
    .await
}

#[tauri::command]
async fn workspace_rename(
    workspace_root: String,
    old_path: String,
    new_path: String,
) -> Result<String, String> {
    run_blocking("workspace_rename", move || {
        workspace::rename_workspace_entry(&workspace_root, &old_path, &new_path)
    })
    .await
}

#[tauri::command]
async fn workspace_delete(workspace_root: String, target_path: String) -> Result<(), String> {
    run_blocking("workspace_delete", move || {
        workspace::delete_workspace_entry(&workspace_root, &target_path)
    })
    .await
}

#[tauri::command]
async fn workspace_search(
    workspace_root: String,
    query: String,
    max_results: Option<usize>,
) -> Result<Vec<SearchMatch>, String> {
    run_blocking("workspace_search", move || {
        workspace::search_workspace(&workspace_root, &query, max_results)
    })
    .await
}

#[tauri::command]
async fn workspace_run_tests(
    workspace_root: String,
    filter: Option<String>,
) -> Result<TestRunResult, String> {
    run_blocking("workspace_run_tests", move || {
        workspace::run_workspace_tests(&workspace_root, filter.as_deref())
    })
    .await
}

#[tauri::command]
async fn git_status(workspace_root: String) -> Result<GitStatusSummary, String> {
    run_blocking("git_status", move || git::git_status(&workspace_root)).await
}

#[tauri::command]
async fn git_diff(
    workspace_root: String,
    file_path: Option<String>,
    staged: bool,
) -> Result<String, String> {
    run_blocking("git_diff", move || {
        git::git_diff(&workspace_root, file_path.as_deref(), staged)
    })
    .await
}

#[tauri::command]
async fn git_stage(workspace_root: String, paths: Vec<String>) -> Result<(), String> {
    run_blocking("git_stage", move || git::git_stage(&workspace_root, paths)).await
}

#[tauri::command]
async fn git_unstage(workspace_root: String, paths: Vec<String>) -> Result<(), String> {
    run_blocking("git_unstage", move || {
        git::git_unstage(&workspace_root, paths)
    })
    .await
}

#[tauri::command]
async fn git_commit(workspace_root: String, message: String) -> Result<String, String> {
    run_blocking("git_commit", move || {
        git::git_commit(&workspace_root, &message)
    })
    .await
}

#[tauri::command]
async fn git_discard(workspace_root: String, paths: Vec<String>) -> Result<(), String> {
    run_blocking("git_discard", move || {
        git::git_discard(&workspace_root, paths)
    })
    .await
}

#[tauri::command]
async fn worktree_list(workspace_root: String) -> Result<Vec<String>, String> {
    run_blocking("worktree_list", move || git::worktree_list(&workspace_root)).await
}

#[tauri::command]
async fn worktree_create(workspace_root: String, name: String) -> Result<String, String> {
    run_blocking("worktree_create", move || {
        git::worktree_create(&workspace_root, &name)
    })
    .await
}

#[tauri::command]
async fn worktree_diff(workspace_root: String, name: String) -> Result<String, String> {
    run_blocking("worktree_diff", move || {
        git::worktree_diff(&workspace_root, &name)
    })
    .await
}

#[tauri::command]
async fn worktree_merge(workspace_root: String, name: String) -> Result<String, String> {
    run_blocking("worktree_merge", move || {
        git::worktree_merge(&workspace_root, &name)
    })
    .await
}

#[tauri::command]
async fn worktree_cherry_pick(workspace_root: String, commit: String) -> Result<String, String> {
    run_blocking("worktree_cherry_pick", move || {
        git::worktree_cherry_pick(&workspace_root, &commit)
    })
    .await
}

#[tauri::command]
async fn worktree_remove(workspace_root: String, name: String) -> Result<(), String> {
    run_blocking("worktree_remove", move || {
        git::worktree_remove(&workspace_root, &name)
    })
    .await
}

#[tauri::command]
async fn worktree_cleanup_all(workspace_root: String) -> Result<(), String> {
    run_blocking("worktree_cleanup_all", move || {
        git::worktree_cleanup_all(&workspace_root)
    })
    .await
}

#[tauri::command]
async fn terminal_spawn(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    id: String,
    cwd: String,
    shell: Option<String>,
) -> Result<String, String> {
    // Offload runtime discovery + ConPTY spawn to a blocking thread so the
    // Tauri command (and the UI thread) are not blocked while collecting
    // installed runtimes or creating the pseudoconsole.
    let app_clone = app.clone();
    let state_clone = state.inner().clone();
    tokio::task::spawn_blocking(move || {
        let installed = runtimes::list_installed(&app_clone).unwrap_or_default();
        let mut env_vars: Vec<(String, String)> = Vec::new();
        let mut extra_path: Vec<String> = Vec::new();
        for rt in &installed {
            if let Ok(bins) = runtimes::runtime_bin_paths(&app_clone, &rt.id) {
                extra_path.extend(bins);
            }
            if let Ok(envs) = runtimes::runtime_env_vars(&app_clone, &rt.id) {
                for e in envs {
                    env_vars.push((e.name, e.value));
                }
            }
        }
        state_clone
            .terminal_manager
            .spawn(&app_clone, id, cwd, env_vars, extra_path, shell)
    })
    .await
    .map_err(|e| format!("terminal spawn task failed: {e}"))?
}

#[tauri::command]
async fn terminal_write(
    state: State<'_, Arc<AppState>>,
    id: String,
    data: String,
) -> Result<(), String> {
    let state_clone = state.inner().clone();
    run_blocking("terminal_write", move || {
        state_clone.terminal_manager.write(&id, &data)
    })
    .await
}

#[tauri::command]
async fn terminal_kill(state: State<'_, Arc<AppState>>, id: String) -> Result<(), String> {
    let state_clone = state.inner().clone();
    run_blocking("terminal_kill", move || {
        state_clone.terminal_manager.kill(&id)
    })
    .await
}

#[tauri::command]
async fn terminal_resize(
    state: State<'_, Arc<AppState>>,
    id: String,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    let state_clone = state.inner().clone();
    run_blocking("terminal_resize", move || {
        state_clone.terminal_manager.resize(&id, cols, rows)
    })
    .await
}

#[derive(serde::Serialize)]
struct LocalExtensionBundleInfo {
    version: String,
    unpacked_dir: Option<String>,
    zip_path: Option<String>,
}

#[tauri::command]
async fn open_external_url(url: String, browser: Option<String>) -> Result<(), String> {
    run_blocking("open_external_url", move || {
        open_external_url_sync(&url, browser.as_deref())
    })
    .await
}

#[tauri::command]
async fn open_path(path: String) -> Result<(), String> {
    run_blocking("open_path", move || open_path_sync(&path)).await
}

fn open_path_sync(path: &str) -> Result<(), String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("Path is required.".to_string());
    }
    if trimmed.contains('\0') || trimmed.chars().any(|c| c.is_control()) {
        return Err("Invalid characters in path.".to_string());
    }
    let target = std::path::PathBuf::from(trimmed);
    if !target.exists() {
        return Err(format!("Path does not exist: {trimmed}"));
    }
    let canonical = target.canonicalize().unwrap_or(target);

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        std::process::Command::new("explorer")
            .arg(&canonical)
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|e| format!("Failed to open path: {e}"))?;
        Ok(())
    }

    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .arg(&canonical)
            .spawn()
            .map_err(|e| format!("Failed to open path: {e}"))?;
        Ok(())
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        std::process::Command::new("xdg-open")
            .arg(&canonical)
            .spawn()
            .map_err(|e| format!("Failed to open path: {e}"))?;
        Ok(())
    }
}

fn open_external_url_sync(url: &str, browser: Option<&str>) -> Result<(), String> {
    let trimmed = url.trim();
    if !(trimmed.starts_with("https://") || trimmed.starts_with("http://")) {
        return Err("Only http:// and https:// URLs can be opened externally.".to_string());
    }
    if trimmed.contains('"') || trimmed.chars().any(|c| c.is_control()) {
        return Err("Invalid characters in URL.".to_string());
    }

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        if browser == Some("edge") {
            let candidates = [
                "msedge",
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ];
            for bin in candidates {
                if std::process::Command::new(bin)
                    .arg(trimmed)
                    .creation_flags(CREATE_NO_WINDOW)
                    .spawn()
                    .is_ok()
                {
                    return Ok(());
                }
            }
        }
        if browser == Some("chrome") {
            let candidates = [
                "chrome",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            ];
            for bin in candidates {
                if std::process::Command::new(bin)
                    .arg(trimmed)
                    .creation_flags(CREATE_NO_WINDOW)
                    .spawn()
                    .is_ok()
                {
                    return Ok(());
                }
            }
        }
        std::process::Command::new("rundll32")
            .args(["url.dll,FileProtocolHandler", trimmed])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|e| format!("Failed to open URL: {e}"))?;
        Ok(())
    }

    #[cfg(not(target_os = "windows"))]
    {
        let opener = if cfg!(target_os = "macos") {
            "open"
        } else {
            "xdg-open"
        };
        std::process::Command::new(opener)
            .arg(trimmed)
            .spawn()
            .map_err(|e| format!("Failed to open URL: {e}"))?;
        Ok(())
    }
}

#[tauri::command]
async fn get_local_extension_bundle(app: AppHandle) -> LocalExtensionBundleInfo {
    tokio::task::spawn_blocking(move || get_local_extension_bundle_sync(&app))
        .await
        .unwrap_or_else(|_| LocalExtensionBundleInfo {
            version: "0.5.0".to_string(),
            unpacked_dir: None,
            zip_path: None,
        })
}

fn get_local_extension_bundle_sync(app: &AppHandle) -> LocalExtensionBundleInfo {
    let mut unpacked_dir: Option<String> = None;
    let mut zip_path: Option<String> = None;

    // 1. Look in Tauri's bundled resource directory (packaged installs)
    if let Ok(resource_dir) = app.path().resource_dir() {
        let bundled_zip = resource_dir.join("browser-agentextension-0.5.0-chrome.zip");
        let bundled_ext = resource_dir.join("chrome-mv3");
        if bundled_zip.is_file() && zip_path.is_none() {
            zip_path = Some(bundled_zip.to_string_lossy().to_string());
        }
        if bundled_ext.is_dir() && unpacked_dir.is_none() {
            unpacked_dir = Some(bundled_ext.to_string_lossy().to_string());
        }
    }

    // 2. Fall back to app_local_data_dir for previously extracted files
    if unpacked_dir.is_none() || zip_path.is_none() {
        if let Ok(data_dir) = app.path().app_local_data_dir() {
            let data_zip = data_dir.join("browser-agentextension-0.5.0-chrome.zip");
            let data_ext = data_dir.join("chrome-mv3");
            if data_zip.is_file() && zip_path.is_none() {
                zip_path = Some(data_zip.to_string_lossy().to_string());
            }
            if data_ext.is_dir() && unpacked_dir.is_none() {
                unpacked_dir = Some(data_ext.to_string_lossy().to_string());
            }
        }
    }

    // 3. Dev-mode fallback: search the filesystem from CARGO_MANIFEST_DIR
    if unpacked_dir.is_none() || zip_path.is_none() {
        if let Ok(mut cur) = std::env::current_dir() {
            for _ in 0..5 {
                let candidate_unpacked = cur
                    .join("KRYTH-BROWSER")
                    .join("apps")
                    .join("extension")
                    .join("dist")
                    .join("chrome-mv3");
                let candidate_zip = cur
                    .join("KRYTH-BROWSER")
                    .join("apps")
                    .join("extension")
                    .join("dist")
                    .join("browser-agentextension-0.5.0-chrome.zip");
                if unpacked_dir.is_none() && candidate_unpacked.is_dir() {
                    unpacked_dir = Some(candidate_unpacked.to_string_lossy().to_string());
                }
                if zip_path.is_none() && candidate_zip.is_file() {
                    zip_path = Some(candidate_zip.to_string_lossy().to_string());
                }
                if unpacked_dir.is_some() && zip_path.is_some() {
                    break;
                }
                if !cur.pop() {
                    break;
                }
            }
        }
    }

    LocalExtensionBundleInfo {
        version: "0.5.0".to_string(),
        unpacked_dir,
        zip_path,
    }
}

// ── Browser Commands ──────────────────────────────────────────────

/// Fetch the shared runtime, if the browser has been started.
pub(crate) fn runtime_of(state: &AppState) -> Result<Arc<BrowserRuntime>, String> {
    state
        .browser_runtime
        .read()
        .map_err(|_| "Browser state unavailable".to_string())?
        .clone()
        .ok_or_else(|| "Browser not started".to_string())
}

#[tauri::command]
async fn browser_create(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    config: Option<BrowserConfig>,
) -> Result<String, String> {
    create_browser_inner(&app, state.inner(), config).await
}

/// Create (or reuse) the one shared WebView2 pane instance. Shared by the
/// `browser_create` and `browser_ensure_ready` commands.
async fn create_browser_inner(
    app: &tauri::AppHandle,
    state: &Arc<AppState>,
    config: Option<BrowserConfig>,
) -> Result<String, String> {
    // Serialize creation: two concurrent callers must not both launch a browser.
    let _create_guard = state.browser_create_lock.lock().await;

    // One shared instance: reuse a live runtime instead of launching a second
    // browser (a second instance would break the "same browser" contract).
    let existing = state
        .browser_runtime
        .read()
        .map_err(|_| "Browser state unavailable".to_string())?
        .clone();
    if let Some(runtime) = existing {
        // A live runtime is reusable only while the CDP socket is open and
        // the WebView2 still has a page target. Ask CDP directly.
        let mut alive = runtime.cdp.is_connected();
        if alive {
            match runtime
                .cdp
                .send(browser::cdp::target::GET_TARGETS, serde_json::json!({}))
                .await
            {
                Ok(targets) => {
                    alive = targets
                        .get("targetInfos")
                        .and_then(|v| v.as_array())
                        .map(|list| {
                            list.iter()
                                .any(|t| t.get("type").and_then(|v| v.as_str()) == Some("page"))
                        })
                        .unwrap_or(false);
                }
                Err(_) => alive = false,
            }
        }
        if alive {
            return Ok(runtime.browser_id.clone());
        }
        // Browser died — tear the stale runtime down first.
        shutdown_browser(app, state).await;
    }

    let cfg = config.unwrap_or_default();
    let port: u16 = 9223;

    // Persistent user-data directory for cookies/logins.
    let user_data = cfg.user_data_dir.clone().unwrap_or_else(|| {
        let dir = std::env::temp_dir().join("KRYTH").join("browser-profile");
        let _ = std::fs::create_dir_all(&dir);
        dir.to_string_lossy().to_string()
    });

    // Get the main Tauri window and create a child WebView2 inside it. The
    // WebView2 gets its own data directory and remote-debugging port so CDP
    // targets contain only pane pages (no KRYTH UI target pollution).
    let window = app
        .get_window("main")
        .ok_or_else(|| "Main window not found".to_string())?;

    // Generate a unique label per creation so a failed/recreated WebView2
    // never collides with a label that hasn't been released yet.
    let browser_id = browser::BrowserId::new().0;
    let webview_label = format!("kryth-browser-pane-{browser_id}");

    // Page targets that already exist on the shared CDP endpoint before this
    // session creates its first pane (a leftover browser process from a
    // crashed session, or a second KRYTH instance sharing the profile). The
    // initial pane's target is whichever page target appears after creation
    // and is not in this set.
    let preexisting = probe_page_target_ids(port).await;
    // Never close another live instance's tabs: only crashed leftovers are
    // safe to reap, and those are what keep stray OS windows alive across
    // restarts.
    let foreign_instance = has_foreign_kryth_instance();

    // Create the first pane (about:blank; React navigates it through CDP).
    // It shares the profile directory and browser arguments with every later
    // pane, so WebView2 attaches all of them to one running browser process:
    // one CDP endpoint, one set of page targets, no separate OS windows.
    let created = build_pane(
        &window,
        app,
        state,
        &user_data,
        &webview_label,
        WebviewUrl::External("about:blank".parse().unwrap()),
    )?;
    let pane_hwnd = created.hwnd;

    // Keep the WebView2 Rust object alive via a boxed raw pointer. The
    // WebView2 runtime process is managed by WebView2 itself; we only own the
    // Rust-side wrapper handle.
    let webview_ptr = Box::into_raw(Box::new(created.webview)) as isize;

    // Poll the WebView2 remote-debugging endpoint for the CDP WebSocket URL.
    let version_url = format!("http://127.0.0.1:{}/json/version", port);
    let mut ws_url = String::new();
    for _ in 0..400 {
        tokio::time::sleep(Duration::from_millis(25)).await;
        let url = version_url.clone();
        let found = tokio::task::spawn_blocking(move || {
            if let Ok(resp) = reqwest::blocking::get(&url) {
                if let Ok(value) = resp.json::<serde_json::Value>() {
                    if let Some(ws) = value.get("webSocketDebuggerUrl").and_then(|v| v.as_str()) {
                        return Some(ws.to_string());
                    }
                }
            }
            None
        })
        .await;
        if let Ok(Some(ws)) = found {
            ws_url = ws;
            break;
        }
    }

    if ws_url.is_empty() {
        // Clean up the pane we created: close it on the UI thread and
        // reclaim the boxed handle.
        close_pane(&window, webview_ptr).await;
        return Err("WebView2 started but its CDP endpoint never came up".to_string());
    }

    // Persistent CDP connection: reader task routes responses and events.
    let conn = browser::cdp::CdpConnection::connect(&ws_url).await?;

    let tabs: Arc<std::sync::RwLock<HashMap<String, TabInfo>>> =
        Arc::new(std::sync::RwLock::new(HashMap::new()));
    let sessions: Arc<std::sync::RwLock<HashMap<String, String>>> =
        Arc::new(std::sync::RwLock::new(HashMap::new()));
    let active: Arc<std::sync::RwLock<Option<String>>> = Arc::new(std::sync::RwLock::new(None));
    let active_generation = Arc::new(std::sync::atomic::AtomicU64::new(1));
    let next_seq = Arc::new(std::sync::atomic::AtomicU64::new(1));
    let last_tabs_emit: Arc<std::sync::Mutex<Option<String>>> =
        Arc::new(std::sync::Mutex::new(None));

    conn.set_handler(browser::build_event_handler(
        app.clone(),
        browser_id.clone(),
        Arc::clone(&conn),
        Arc::clone(&tabs),
        Arc::clone(&sessions),
        Arc::clone(&active),
        Arc::clone(&active_generation),
        Arc::clone(&next_seq),
        Arc::clone(&last_tabs_emit),
    ));

    // Correlate the pane created above with its page target. This identity is
    // what lets every later command address the tab by target id, and it is
    // what distinguishes "our" target from anything already on the endpoint.
    let initial_target = match await_new_page_target(&conn, &preexisting, 80).await {
        Ok(id) => id,
        Err(err) => {
            close_pane(&window, webview_ptr).await;
            return Err(err);
        }
    };

    // Reap crashed-session leftovers now that our own target is known: their
    // top-level windows are exactly the stray windows this pane-per-tab model
    // exists to prevent. Skipped when another KRYTH instance is alive.
    if !foreign_instance && !preexisting.is_empty() {
        for id in &preexisting {
            let _ = conn
                .send(
                    browser::cdp::target::CLOSE_TARGET,
                    serde_json::json!({ "targetId": id }),
                )
                .await;
        }
        for _ in 0..20 {
            let leftovers = conn
                .send(browser::cdp::target::GET_TARGETS, serde_json::json!({}))
                .await
                .map(|targets| {
                    targets
                        .get("targetInfos")
                        .and_then(|v| v.as_array())
                        .map(|list| {
                            list.iter().any(|t| {
                                t.get("type").and_then(|v| v.as_str()) == Some("page")
                                    && t.get("targetId")
                                        .and_then(|v| v.as_str())
                                        .is_some_and(|id| preexisting.contains(id))
                            })
                        })
                        .unwrap_or(false)
                })
                .unwrap_or(false);
            if !leftovers {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    }

    // Auto-attach to every page target (flatten) so tabs opened by Patchright
    // and tabs opened by the UI land in the same registry.
    conn.send(
        browser::cdp::target::SET_AUTO_ATTACH,
        serde_json::json!({
            "autoAttach": true,
            "waitForDebuggerOnStart": false,
            "flatten": true,
        }),
    )
    .await?;

    // Adopt page targets that already exist (WebView2's initial tab).
    let targets = conn
        .send(browser::cdp::target::GET_TARGETS, serde_json::json!({}))
        .await?;
    let existing_targets: Vec<serde_json::Value> = targets
        .get("targetInfos")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    for info in existing_targets {
        if info.get("type").and_then(|v| v.as_str()) != Some("page") {
            continue;
        }
        let Some(target_id) = info.get("targetId").and_then(|v| v.as_str()) else {
            continue;
        };
        // Foreign/orphan targets have no pane in this window; never attach
        // them or they would surface as tabs that render nowhere.
        if preexisting.contains(target_id) {
            continue;
        }
        let already_attached = sessions
            .read()
            .map(|map| map.contains_key(target_id))
            .unwrap_or(false);
        if already_attached {
            continue;
        }
        let _ = conn
            .send(
                browser::cdp::target::ATTACH_TO_TARGET,
                serde_json::json!({ "targetId": target_id, "flatten": true }),
            )
            .await;
    }

    // Wait for the first attached page session: navigation needs one.
    for _ in 0..60 {
        let has_session = sessions.read().map(|map| !map.is_empty()).unwrap_or(false);
        if has_session {
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }

    // Registry fallback: the target-created event normally inserts this entry
    // first; guarantee the initial pane is never a ghost tab.
    {
        let mut tabs_map = tabs.write().unwrap_or_else(|e| e.into_inner());
        tabs_map
            .entry(initial_target.clone())
            .or_insert_with(|| TabInfo {
                tab_id: initial_target.clone(),
                url: "about:blank".to_string(),
                title: String::new(),
                active: false,
                favicon: None,
                seq: next_seq.fetch_add(1, Ordering::SeqCst),
                is_loading: false,
                can_go_back: false,
                can_go_forward: false,
            });
    }

    // The initial pane owns its target from now on.
    let mut panes = HashMap::new();
    panes.insert(
        initial_target,
        PaneHandle {
            ptr: webview_ptr,
            label: webview_label,
            hwnd: pane_hwnd,
        },
    );

    let runtime = Arc::new(BrowserRuntime {
        browser_id: browser_id.clone(),
        cdp: Arc::clone(&conn),
        ws_url: ws_url.clone(),
        cdp_port: port,
        user_data_dir: PathBuf::from(&user_data),
        panes: std::sync::Mutex::new(panes),
        last_surface: std::sync::Mutex::new(None),
        tabs,
        sessions,
        active_target: active,
        next_seq,
        tab_lock: tokio::sync::Mutex::new(()),
        last_tabs_emit,
        active_generation: Arc::new(AtomicU64::new(1)),
        interaction_owner: Arc::new(std::sync::RwLock::new("agent".to_string())),
    });

    {
        let mut slot = state
            .browser_runtime
            .write()
            .map_err(|_| "Browser state unavailable".to_string())?;
        *slot = Some(Arc::clone(&runtime));
    }

    browser::publish_tabs(&app, &runtime);
    Ok(browser_id)
}

/// Resolve the target + session for a command (explicit tab or active tab).
pub(crate) fn session_of(runtime: &BrowserRuntime, tab_id: Option<&str>) -> Result<(String, String), String> {
    let target = match tab_id {
        Some(id) => {
            let exists = runtime
                .tabs
                .read()
                .map(|tabs| tabs.contains_key(id))
                .unwrap_or(false);
            if !exists {
                return Err(format!("BROWSER_TAB_NOT_FOUND: tab '{}' is not open.", id));
            }
            id.to_string()
        }
        None => runtime
            .active_target_id()
            .or_else(|| {
                let tabs = runtime.tabs.read().unwrap_or_else(|e| e.into_inner());
                let mut list: Vec<&TabInfo> = tabs.values().collect();
                list.sort_by_key(|tab| tab.seq);
                list.first().map(|tab| tab.tab_id.clone())
            })
            .ok_or_else(|| "No browser tab is open".to_string())?,
    };
    let session = runtime
        .session_for(&target)
        .ok_or_else(|| format!("BROWSER_TAB_NOT_ATTACHED: tab '{}' is not attached.", target))?;
    Ok((target, session))
}

// ── Pane-per-tab helpers ───────────────────────────────────────────

/// Browser arguments shared by every pane. The string must stay byte-for-
/// byte identical across panes: WebView2 only lets a pane join the profile's
/// already-running browser process when its `CoreWebView2EnvironmentOptions`
/// match, and the debug port must be the one that process already owns.
const PANE_BROWSER_ARGS: &str =
    "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection --remote-debugging-port=9223";

/// A freshly created child WebView2 pane, before it is registered.
struct NewPane {
    webview: Webview,
    /// Native child window handle (`0` when it could not be resolved).
    hwnd: isize,
}

/// Collect the native handles of every `WRY_WEBVIEW` child of `window`
/// (the main webview and all pane hosts use this wry window class).
#[cfg(windows)]
fn webview_child_hwnds(window: &tauri::Window) -> std::collections::HashSet<isize> {
    use windows::core::BOOL;
    use windows::Win32::Foundation::{HWND, LPARAM};
    use windows::Win32::UI::WindowsAndMessaging::{EnumChildWindows, GetClassNameW};

    let mut set = std::collections::HashSet::new();
    let Ok(main_hwnd) = window.hwnd() else {
        return set;
    };

    extern "system" fn enum_proc(hwnd: HWND, lparam: LPARAM) -> BOOL {
        let set = unsafe { &mut *(lparam.0 as *mut std::collections::HashSet<isize>) };
        let mut class_buf = [0u16; 256];
        let len = unsafe { GetClassNameW(hwnd, &mut class_buf) };
        let class_name = String::from_utf16_lossy(&class_buf[..len as usize]);
        if class_name == "WRY_WEBVIEW" {
            set.insert(hwnd.0 as isize);
        }
        BOOL(1)
    }

    unsafe {
        let _ = EnumChildWindows(
            Some(main_hwnd),
            Some(enum_proc),
            LPARAM(&mut set as *mut std::collections::HashSet<isize> as isize),
        );
    }
    set
}

/// Resolve the pane's native child window by diffing `WRY_WEBVIEW` children
/// across the `add_child` call. wry normally creates the child window
/// synchronously; poll briefly in case it is deferred to the UI thread.
#[cfg(windows)]
fn resolve_pane_hwnd(window: &tauri::Window, before: &std::collections::HashSet<isize>) -> isize {
    for _ in 0..40 {
        let after = webview_child_hwnds(window);
        let mut fresh: Vec<isize> = after.difference(before).copied().collect();
        if !fresh.is_empty() {
            fresh.sort_unstable();
            return fresh[0];
        }
        std::thread::sleep(Duration::from_millis(25));
    }
    0
}

#[cfg(not(windows))]
fn resolve_pane_hwnd(_window: &tauri::Window, _before: &std::collections::HashSet<isize>) -> isize {
    0
}

/// Create one child WebView2 pane inside `window`.
///
/// Every pane uses the same profile directory and the same browser
/// arguments, so WebView2 attaches the new controller to the browser
/// process that is already running — the same CDP endpoint on port 9223.
/// A raw CDP `Target.createTarget` cannot do this: inside a pane webview
/// it spawns a separate top-level OS window (the stray `about:blank`
/// window), which is exactly the behaviour this model replaces.
fn build_pane(
    window: &tauri::Window,
    app: &AppHandle,
    state: &Arc<AppState>,
    user_data: &str,
    label: &str,
    initial_url: WebviewUrl,
) -> Result<NewPane, String> {
    // Capture handles for the new-window handler (must be Send + 'static).
    let new_window_app = app.clone();
    let new_window_state = state.clone();

    #[cfg(windows)]
    let hwnds_before = webview_child_hwnds(window);

    let webview = window
        .add_child(
            tauri::WebviewBuilder::new(label, initial_url)
                .data_directory(PathBuf::from(user_data))
                .additional_browser_args(PANE_BROWSER_ARGS)
                .on_new_window(move |url, _features| {
                    // Never open a separate OS window: open an in-panel pane
                    // tab in the same shared browser process instead.
                    let app = new_window_app.clone();
                    let state = new_window_state.clone();
                    let target_url = if url.as_str().is_empty() {
                        "about:blank".to_string()
                    } else {
                        url.to_string()
                    };
                    tokio::spawn(async move {
                        // Resolve the runtime to an Arc first: holding the
                        // AppState read guard across awaits would make this
                        // future non-Send.
                        let Ok(runtime) = runtime_arc(&state) else {
                            return;
                        };
                        let _ = open_tab_pane(&app, &state, &runtime, &target_url).await;
                    });
                    tauri::webview::NewWindowResponse::Deny
                }),
            tauri::Position::Physical((0, 0).into()),
            tauri::Size::Physical((0, 0).into()),
        )
        .map_err(|e| format!("Failed to create child WebView2: {e}"))?;

    #[cfg(windows)]
    let hwnd = resolve_pane_hwnd(window, &hwnds_before);
    #[cfg(not(windows))]
    let hwnd = 0;

    Ok(NewPane { webview, hwnd })
}

/// Page target ids already present on the shared CDP endpoint before this
/// session creates its first pane. Empty when nothing owns the port yet
/// (the normal fresh-start case).
async fn probe_page_target_ids(port: u16) -> std::collections::HashSet<String> {
    let url = format!("http://127.0.0.1:{port}/json/list");
    tokio::task::spawn_blocking(move || {
        let mut ids = std::collections::HashSet::new();
        if let Ok(resp) = reqwest::blocking::get(&url) {
            if let Ok(list) = resp.json::<Vec<serde_json::Value>>() {
                for target in list {
                    if target.get("type").and_then(|v| v.as_str()) == Some("page") {
                        if let Some(id) = target.get("id").and_then(|v| v.as_str()) {
                            ids.insert(id.to_string());
                        }
                    }
                }
            }
        }
        ids
    })
    .await
    .unwrap_or_default()
}

/// True when another live process runs the same executable (a second KRYTH
/// instance that would share the browser profile). Crashed leftovers do not
/// count: only a live process owns tabs we must not close.
#[cfg(windows)]
fn has_foreign_kryth_instance() -> bool {
    use windows::Win32::Foundation::CloseHandle;
    use windows::Win32::System::Diagnostics::ToolHelp::{
        CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W,
        TH32CS_SNAPPROCESS,
    };

    let our_pid = std::process::id();
    let Some(our_name) = std::env::current_exe().ok().and_then(|path| {
        path.file_name()
            .map(|name| name.to_string_lossy().to_lowercase())
    }) else {
        return false;
    };

    unsafe {
        let Ok(snapshot) = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) else {
            return false;
        };
        let mut foreign = false;
        let mut entry = PROCESSENTRY32W::default();
        entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
        if Process32FirstW(snapshot, &mut entry).is_ok() {
            loop {
                let name = String::from_utf16_lossy(&entry.szExeFile).to_lowercase();
                if name == our_name && entry.th32ProcessID != our_pid {
                    foreign = true;
                    break;
                }
                if Process32NextW(snapshot, &mut entry).is_err() {
                    break;
                }
            }
        }
        let _ = CloseHandle(snapshot);
        foreign
    }
}

#[cfg(not(windows))]
fn has_foreign_kryth_instance() -> bool {
    false
}

/// Poll CDP for the single page target that was not present in `before` —
/// the target that belongs to the pane we just created. Callers hold
/// `tab_lock`, so under normal operation exactly one target appears.
async fn await_new_page_target(
    cdp: &Arc<browser::cdp::CdpConnection>,
    before: &std::collections::HashSet<String>,
    attempts: usize,
) -> Result<String, String> {
    for _ in 0..attempts {
        let targets = cdp
            .send(browser::cdp::target::GET_TARGETS, serde_json::json!({}))
            .await
            .map_err(|e| format!("CDP target query failed: {e}"))?;
        if let Some(list) = targets.get("targetInfos").and_then(|v| v.as_array()) {
            let mut fresh: Vec<String> = list
                .iter()
                .filter(|info| info.get("type").and_then(|v| v.as_str()) == Some("page"))
                .filter_map(|info| {
                    info.get("targetId")
                        .and_then(|v| v.as_str())
                        .map(|id| id.to_string())
                })
                .filter(|id| !before.contains(id))
                .collect();
            if fresh.len() == 1 {
                return Ok(fresh.pop().expect("length checked"));
            }
            if fresh.len() > 1 {
                // Serialization covers our own flows; more than one fresh
                // target means an external CDP client raced us. Adopt the
                // first so pane and target stay paired.
                fresh.sort();
                return Ok(fresh.into_iter().next().expect("length checked"));
            }
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    Err("New browser tab never appeared in the shared WebView2".to_string())
}

/// Close a boxed pane webview on the UI thread and reclaim its handle.
async fn close_pane(window: &tauri::Window, ptr: isize) {
    let _ = run_on_main_thread(window, move || {
        let webview = unsafe { Box::from_raw(ptr as *mut Webview) };
        let _ = webview.close();
    })
    .await;
}

/// A pane collected for a UI-thread layout pass.
#[derive(Clone)]
struct PaneEntry {
    target_id: String,
    ptr: isize,
    hwnd: isize,
}

/// Snapshot the pane registry for a UI-thread layout pass.
fn pane_entries(runtime: &BrowserRuntime) -> Vec<PaneEntry> {
    runtime
        .panes
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .iter()
        .map(|(target_id, handle)| PaneEntry {
            target_id: target_id.clone(),
            ptr: handle.ptr,
            hwnd: handle.hwnd,
        })
        .collect()
}

/// Position every pane at `rect` and show only the active tab's pane when
/// the surface is visible; otherwise park all panes hidden at 1x1. Runs on
/// the UI thread (show/hide and `SetWindowPos` need it).
fn apply_panes(
    panes: &[PaneEntry],
    active: Option<&str>,
    rect: (i32, i32, i32, i32),
    visible: bool,
) {
    let (x, y, width, height) = rect;
    let width = width.max(1);
    let height = height.max(1);
    for pane in panes {
        let webview = unsafe { &*(pane.ptr as *mut Webview) };

        // Pass physical (already DPI-scaled) coords so wry's async
        // SetWindowPos does not re-scale using the child hwnd's (1.0)
        // scale factor, which previously left the webview at CSS size.
        let _ = webview.set_bounds(tauri::Rect {
            position: tauri::Position::Physical((x, y).into()),
            size: tauri::Size::Physical((width, height).into()),
        });

        // Tauri's set_bounds does not reliably move a child WebView2 on this
        // display (the async SetWindowPos never lands), so position the pane
        // directly with the synchronous Windows API on its own handle — no
        // window-enumeration heuristic that would break with several panes.
        #[cfg(windows)]
        if pane.hwnd != 0 {
            use windows::Win32::Foundation::HWND;
            use windows::Win32::UI::WindowsAndMessaging::{SetWindowPos, SWP_NOACTIVATE};
            let _ = unsafe {
                SetWindowPos(
                    HWND(pane.hwnd as *mut std::ffi::c_void),
                    Some(HWND(std::ptr::null_mut())),
                    x,
                    y,
                    width,
                    height,
                    SWP_NOACTIVATE,
                )
            };
        }

        if visible && active == Some(pane.target_id.as_str()) {
            let _ = webview.show();
        } else {
            let _ = webview.hide();
        }
    }
}

/// Reposition every pane at the stored surface rect and show only the
/// active tab's pane (nothing is shown until React reports a surface).
async fn sync_pane_surface(window: &tauri::Window, runtime: &BrowserRuntime) -> Result<(), String> {
    let surface = runtime
        .last_surface
        .lock()
        .map(|guard| *guard)
        .unwrap_or(None);
    let panes = pane_entries(runtime);
    if panes.is_empty() {
        return Ok(());
    }
    let active = runtime.active_target_id();
    let (rect, visible) = match surface {
        Some((x, y, width, height, is_visible)) => ((x, y, width, height), is_visible),
        // No surface report yet: keep every pane parked and hidden until
        // React lays the panel out.
        None => ((0, 0, 1, 1), false),
    };
    run_on_main_thread(window, move || {
        apply_panes(&panes, active.as_deref(), rect, visible)
    })
    .await
}

/// Resolve the shared browser runtime as a plain `Arc` (the read guard is
/// dropped before any `.await`, so callers can be spawned on tokio).
fn runtime_arc(state: &Arc<AppState>) -> Result<Arc<BrowserRuntime>, String> {
    state
        .browser_runtime
        .read()
        .map_err(|_| "Browser state unavailable".to_string())?
        .clone()
        .ok_or_else(|| "Browser not started".to_string())
}

/// Open `target_url` in a new tab backed by its own child WebView2 pane,
/// make it the active tab and show it in the panel surface.
///
/// Every pane shares the profile directory and browser arguments, so the
/// new controller attaches to the already-running browser process (the same
/// CDP endpoint) instead of opening a separate OS window — which is what a
/// raw CDP `Target.createTarget` does inside a pane webview. Serialized by
/// `tab_lock` so the target created for the pane can be identified
/// unambiguously.
async fn open_tab_pane(
    app: &AppHandle,
    state: &Arc<AppState>,
    runtime: &Arc<BrowserRuntime>,
    target_url: &str,
) -> Result<String, String> {
    let _guard = runtime.tab_lock.lock().await;

    let window = app
        .get_window("main")
        .ok_or_else(|| "Main window not found".to_string())?;

    // Snapshot page targets while holding the tab lock: the pane created
    // below must be the only new target that appears.
    let mut before = std::collections::HashSet::new();
    if let Ok(targets) = runtime
        .cdp
        .send(browser::cdp::target::GET_TARGETS, serde_json::json!({}))
        .await
    {
        if let Some(list) = targets.get("targetInfos").and_then(|v| v.as_array()) {
            for info in list {
                if info.get("type").and_then(|v| v.as_str()) == Some("page") {
                    if let Some(id) = info.get("targetId").and_then(|v| v.as_str()) {
                        before.insert(id.to_string());
                    }
                }
            }
        }
    }

    // `WebviewUrl` needs a valid absolute URL; scheme-less input ("example
    // .com", search terms) falls back to about:blank and is navigated
    // through CDP after the pane attaches — the same navigation pipeline the
    // old `Target.createTarget` used, so URL fixup behaviour is unchanged.
    let (initial_url, deferred_nav) = match target_url.parse() {
        Ok(url) => (WebviewUrl::External(url), false),
        Err(_) => (
            WebviewUrl::External("about:blank".parse().expect("literal parses")),
            true,
        ),
    };

    let label = format!("kryth-browser-pane-{}", browser::BrowserId::new().0);
    let user_data = runtime.user_data_dir.to_string_lossy().to_string();
    let created = build_pane(&window, app, state, &user_data, &label, initial_url)?;
    let ptr = Box::into_raw(Box::new(created.webview)) as isize;

    let target_id = match await_new_page_target(&runtime.cdp, &before, 80).await {
        Ok(id) => id,
        Err(err) => {
            close_pane(&window, ptr).await;
            return Err(err);
        }
    };

    // Register the pane for its target before anything else can observe it.
    {
        let mut panes = runtime.panes.lock().unwrap_or_else(|e| e.into_inner());
        panes.insert(
            target_id.clone(),
            PaneHandle {
                ptr,
                label,
                hwnd: created.hwnd,
            },
        );
    }

    // Wait for auto-attach so the tab carries a session before activation.
    let mut attached = false;
    for _ in 0..40 {
        if runtime.session_for(&target_id).is_some() {
            attached = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    if !attached {
        let _ = runtime
            .cdp
            .send(
                browser::cdp::target::ATTACH_TO_TARGET,
                serde_json::json!({ "targetId": target_id, "flatten": true }),
            )
            .await;
        for _ in 0..40 {
            if runtime.session_for(&target_id).is_some() {
                attached = true;
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    }
    if !attached {
        // Roll the half-created tab back so no pane or target outlives it.
        let handle = runtime
            .panes
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .remove(&target_id);
        if let Some(handle) = handle {
            close_pane(&window, handle.ptr).await;
        }
        let _ = runtime
            .cdp
            .send(
                browser::cdp::target::CLOSE_TARGET,
                serde_json::json!({ "targetId": target_id }),
            )
            .await;
        return Err("New browser tab failed to attach to the native WebView2".to_string());
    }

    // Registry entry (the target-created event may already have inserted it).
    {
        let mut tabs = runtime.tabs.write().unwrap_or_else(|e| e.into_inner());
        tabs.entry(target_id.clone()).or_insert_with(|| TabInfo {
            tab_id: target_id.clone(),
            url: target_url.to_string(),
            title: String::new(),
            active: false,
            favicon: None,
            seq: runtime.next_seq.fetch_add(1, Ordering::SeqCst),
            is_loading: !target_url.is_empty() && target_url != "about:blank",
            can_go_back: false,
            can_go_forward: false,
        });
    }

    // Navigate URLs that `WebviewUrl` could not parse directly.
    if deferred_nav {
        if let Some(session) = runtime.session_for(&target_id) {
            let _ = runtime
                .cdp
                .send_session(
                    browser::cdp::page::NAVIGATE,
                    serde_json::json!({ "url": target_url }),
                    &session,
                )
                .await;
        }
    }

    // Activate (focus) the new tab, then swap the visible pane.
    let _ = runtime
        .cdp
        .send(
            browser::cdp::target::ACTIVATE_TARGET,
            serde_json::json!({ "targetId": target_id }),
        )
        .await;
    *runtime
        .active_target
        .write()
        .map_err(|_| "Browser state unavailable".to_string())? = Some(target_id.clone());
    // Increment generation for active tab change
    runtime.active_generation.fetch_add(1, Ordering::SeqCst);

    let _ = sync_pane_surface(&window, &runtime).await;
    browser::publish_tabs(app, &runtime);
    Ok(target_id)
}

#[tauri::command]
async fn browser_ensure_ready(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
) -> Result<serde_json::Value, String> {
    let browser_id = create_browser_inner(&app, state.inner(), None).await?;
    let runtime = runtime_of(&state)?;
    Ok(serde_json::json!({
        "browser_id": browser_id,
        "cdp_ws_url": runtime.ws_url,
        "active_tab_id": runtime.active_target_id(),
        "active_generation": runtime.active_generation.load(Ordering::SeqCst),
    }))
}

#[tauri::command]
async fn browser_get_cdp_endpoint(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
) -> Result<Option<String>, String> {
    let Ok(runtime) = runtime_of(&state) else {
        return Ok(None);
    };
    if !browser_id.is_empty() && runtime.browser_id != browser_id {
        return Ok(None);
    }
    Ok(Some(runtime.ws_url.clone()))
}

#[tauri::command]
async fn browser_list_tabs(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
) -> Result<Vec<TabInfo>, String> {
    // Not started / unknown id → empty list, never an error: the panel shows
    // its "Browser not started" state instead of a failure banner.
    let Ok(runtime) = runtime_of(&state) else {
        return Ok(Vec::new());
    };
    if !browser_id.is_empty() && runtime.browser_id != browser_id {
        return Ok(Vec::new());
    }
    Ok(runtime.tab_list())
}

#[tauri::command]
async fn browser_new_tab(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    url: Option<String>,
) -> Result<TabInfo, String> {
    let runtime = runtime_of(&state)?;
    if !browser_id.is_empty() && runtime.browser_id != browser_id {
        return Err("Unknown browser instance".to_string());
    }
    let target_url = url.unwrap_or_else(|| "about:blank".to_string());

    // A new tab is a new child WebView2 pane inside the panel — never a CDP
    // `Target.createTarget`, which opens a separate OS window in a pane
    // webview. `open_tab_pane` owns the tab lock, pane creation, target
    // correlation, activation and the surface swap.
    let target_id = open_tab_pane(&app, &state, &runtime, &target_url).await?;

    if let Some(session) = runtime.session_for(&target_id) {
        let app2 = app.clone();
        let browser_id2 = runtime.browser_id.clone();
        let cdp2 = Arc::clone(&runtime.cdp);
        let tabs2 = Arc::clone(&runtime.tabs);
        let active2 = Arc::clone(&runtime.active_target);
        let active_gen2 = Arc::clone(&runtime.active_generation);
        let last2 = Arc::clone(&runtime.last_tabs_emit);
        let tid2 = target_id.clone();
        tokio::spawn(async move {
            tokio::time::sleep(Duration::from_millis(120)).await;
            browser::refresh_tab_meta(
                &app2,
                &browser_id2,
                &cdp2,
                &tabs2,
                &active2,
                &active_gen2,
                &last2,
                &tid2,
                &session,
            )
            .await;
        });
    }

    let tab = runtime
        .tabs
        .read()
        .map_err(|_| "Browser state unavailable".to_string())?
        .get(&target_id)
        .cloned()
        .unwrap_or(TabInfo {
            tab_id: target_id,
            url: target_url,
            title: String::new(),
            active: true,
            favicon: None,
            seq: 0,
            is_loading: false,
            can_go_back: false,
            can_go_forward: false,
        });
    Ok(tab)
}

#[tauri::command]
async fn browser_close_tab(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: String,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    if !browser_id.is_empty() && runtime.browser_id != browser_id {
        return Err("Unknown browser instance".to_string());
    }
    let _guard = runtime.tab_lock.lock().await;
    let (tab_count, exists) = {
        let tabs_guard = runtime.tabs.read().unwrap_or_else(|e| e.into_inner());
        (tabs_guard.len(), tabs_guard.contains_key(&tab_id))
    };
    if !exists {
        return Err(format!("BROWSER_TAB_NOT_FOUND: tab '{}' is not open.", tab_id));
    }

    // Last tab: do not tear down the shared WebView2 target. Reset it to a
    // fresh blank page so navigate and create_tab keep working.
    if tab_count <= 1 {
        if let Ok((_target, session)) = session_of(&runtime, Some(&tab_id)) {
            let _ = runtime
                .cdp
                .send_session(
                    browser::cdp::page::NAVIGATE,
                    serde_json::json!({ "url": "about:blank" }),
                    &session,
                )
                .await;
            let _ = runtime
                .cdp
                .send_session("Page.resetNavigationHistory", serde_json::json!({}), &session)
                .await;
        }
        if let Some(tab) = runtime
            .tabs
            .write()
            .unwrap_or_else(|e| e.into_inner())
            .get_mut(&tab_id)
        {
            tab.url = "about:blank".to_string();
            tab.title = String::new();
            tab.is_loading = false;
            tab.can_go_back = false;
            tab.can_go_forward = false;
        }
        *runtime
            .active_target
            .write()
            .map_err(|_| "Browser state unavailable".to_string())? = Some(tab_id.clone());
        browser::publish_tabs(&app, &runtime);
        return Ok(BrowserResult {
            ok: true,
            browser_id: Some(runtime.browser_id.clone()),
            tab_id: Some(tab_id),
            url: Some("about:blank".to_string()),
            title: None,
            error: None,
        });
    }

    let was_active = runtime
        .active_target
        .read()
        .unwrap_or_else(|e| e.into_inner())
        .as_deref()
        == Some(tab_id.as_str());

    // Deterministic neighbor: previous tab if one exists, otherwise the next.
    let neighbor: Option<String> = {
        let tabs = runtime.tabs.read().unwrap_or_else(|e| e.into_inner());
        let mut ordered: Vec<(u64, String)> = tabs
            .values()
            .map(|tab| (tab.seq, tab.tab_id.clone()))
            .collect();
        ordered.sort();
        ordered
            .iter()
            .position(|(_, id)| id == &tab_id)
            .and_then(|index| {
                if index > 0 {
                    ordered.get(index - 1).map(|(_, id)| id.clone())
                } else {
                    ordered.get(index + 1).map(|(_, id)| id.clone())
                }
            })
    };

    // Close an inactive tab without activating it first.
    //
    // A pane-backed tab is torn down by closing its child WebView2: the
    // controller owns the page target, so the target dies with the pane.
    // Targets without a pane (leftovers owned by a foreign instance) fall
    // back to a plain CDP close.
    let pane = runtime
        .panes
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .remove(&tab_id);
    if let Some(handle) = pane {
        if let Some(window) = app.get_window("main") {
            close_pane(&window, handle.ptr).await;
        }
        // Controller close normally destroys the target (targetDestroyed
        // removes it from the registry); fall back to CDP if it lingers.
        let mut gone = false;
        for _ in 0..40 {
            gone = runtime
                .tabs
                .read()
                .map(|tabs| !tabs.contains_key(&tab_id))
                .unwrap_or(false);
            if gone {
                break;
            }
            tokio::time::sleep(Duration::from_millis(25)).await;
        }
        if !gone {
            let _ = runtime
                .cdp
                .send(
                    browser::cdp::target::CLOSE_TARGET,
                    serde_json::json!({ "targetId": tab_id }),
                )
                .await;
        }
    } else {
        let _ = runtime
            .cdp
            .send(
                browser::cdp::target::CLOSE_TARGET,
                serde_json::json!({ "targetId": tab_id }),
            )
            .await;
    }

    for _ in 0..40 {
        let gone = runtime
            .tabs
            .read()
            .map(|tabs| !tabs.contains_key(&tab_id))
            .unwrap_or(false);
        if gone {
            break;
        }
        tokio::time::sleep(Duration::from_millis(25)).await;
    }
    runtime
        .tabs
        .write()
        .unwrap_or_else(|e| e.into_inner())
        .remove(&tab_id);
    runtime
        .sessions
        .write()
        .unwrap_or_else(|e| e.into_inner())
        .remove(&tab_id);

    let next_to_activate: Option<String> = {
        let mut active = runtime
            .active_target
            .write()
            .unwrap_or_else(|e| e.into_inner());
        if was_active || active.as_deref() == Some(tab_id.as_str()) || active.is_none() {
            let next = neighbor.or_else(|| {
                let tabs = runtime.tabs.read().unwrap_or_else(|e| e.into_inner());
                let mut ordered: Vec<(u64, String)> = tabs
                    .values()
                    .map(|tab| (tab.seq, tab.tab_id.clone()))
                    .collect();
                ordered.sort();
                ordered.first().map(|(_, id)| id.clone())
            });
            *active = next.clone();
            next
        } else {
            None
        }
    };
    if let Some(next_id) = next_to_activate.as_deref() {
        let _ = runtime
            .cdp
            .send(
                browser::cdp::target::ACTIVATE_TARGET,
                serde_json::json!({ "targetId": next_id }),
            )
            .await;
        // Increment generation for active tab change
        runtime.active_generation.fetch_add(1, Ordering::SeqCst);
        if let Some(session) = runtime.session_for(next_id) {
            let app2 = app.clone();
            let browser_id2 = runtime.browser_id.clone();
            let cdp2 = Arc::clone(&runtime.cdp);
            let tabs2 = Arc::clone(&runtime.tabs);
            let active2 = Arc::clone(&runtime.active_target);
            let active_gen2 = Arc::clone(&runtime.active_generation);
            let last2 = Arc::clone(&runtime.last_tabs_emit);
            let next2 = next_id.to_string();
            tokio::spawn(async move {
                tokio::time::sleep(Duration::from_millis(60)).await;
                browser::refresh_tab_meta(
                    &app2,
                    &browser_id2,
                    &cdp2,
                    &tabs2,
                    &active2,
                    &active_gen2,
                    &last2,
                    &next2,
                    &session,
                )
                .await;
            });
        }
    }
    // Swap the visible pane to the neighbor that just became active (or
    // re-assert the current one when a background tab was closed).
    if let Some(window) = app.get_window("main") {
        let _ = sync_pane_surface(&window, &runtime).await;
    }
    browser::publish_tabs(&app, &runtime);

    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(tab_id),
        url: None,
        title: None,
        error: None,
    })
}

#[tauri::command]
async fn browser_switch_tab(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: String,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    if !browser_id.is_empty() && runtime.browser_id != browser_id {
        return Err("Unknown browser instance".to_string());
    }
    let _guard = runtime.tab_lock.lock().await;
    let exists = runtime
        .tabs
        .read()
        .unwrap_or_else(|e| e.into_inner())
        .contains_key(&tab_id);
    if !exists {
        return Err(format!("BROWSER_TAB_NOT_FOUND: tab '{}' is not open.", tab_id));
    }
    if runtime.session_for(&tab_id).is_none() {
        let _ = runtime
            .cdp
            .send(
                browser::cdp::target::ATTACH_TO_TARGET,
                serde_json::json!({ "targetId": tab_id, "flatten": true }),
            )
            .await;
        for _ in 0..20 {
            if runtime.session_for(&tab_id).is_some() {
                break;
            }
            tokio::time::sleep(Duration::from_millis(25)).await;
        }
    }
    let session = runtime
        .session_for(&tab_id)
        .ok_or_else(|| format!("BROWSER_TAB_NOT_ATTACHED: tab '{}' is not attached.", tab_id))?;
    runtime
        .cdp
        .send(
            browser::cdp::target::ACTIVATE_TARGET,
            serde_json::json!({ "targetId": tab_id }),
        )
        .await?;
    *runtime
        .active_target
        .write()
        .map_err(|_| "Browser state unavailable".to_string())? = Some(tab_id.clone());
    // Increment generation for active tab change
    runtime.active_generation.fetch_add(1, Ordering::SeqCst);
    // Swap the visible pane to the newly active tab (hides the rest). A tab
    // without a pane hides every pane — honest blank instead of showing the
    // wrong page.
    if let Some(window) = app.get_window("main") {
        let _ = sync_pane_surface(&window, &runtime).await;
    }
    browser::publish_tabs(&app, &runtime);
    let app2 = app.clone();
    let browser_id2 = runtime.browser_id.clone();
    let cdp2 = Arc::clone(&runtime.cdp);
    let tabs2 = Arc::clone(&runtime.tabs);
    let active2 = Arc::clone(&runtime.active_target);
    let active_gen2 = Arc::clone(&runtime.active_generation);
    let last2 = Arc::clone(&runtime.last_tabs_emit);
    let tid2 = tab_id.clone();
    tokio::spawn(async move {
        browser::refresh_tab_meta(
            &app2,
            &browser_id2,
            &cdp2,
            &tabs2,
            &active2,
            &active_gen2,
            &last2,
            &tid2,
            &session,
        )
        .await;
    });

    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(tab_id),
        url: None,
        title: None,
        error: None,
    })
}

/// Validate the generation token against the runtime's active generation.
/// Returns Ok(()) if the generation matches or is not provided, Err if it's stale.
pub fn validate_generation(runtime: &BrowserRuntime, generation: Option<u64>) -> Result<(), String> {
    if let Some(gen) = generation {
        let current = runtime.active_generation.load(Ordering::SeqCst);
        if gen != current {
            return Err(format!(
                "BROWSER_GENERATION_MISMATCH: expected generation {}, got {} (tab switched during command)",
                current, gen
            ));
        }
    }
    Ok(())
}

#[tauri::command]
async fn browser_navigate(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    params: NavigateParams,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    // Validate generation token to prevent stale commands after tab switch
    validate_generation(&runtime, params._generation)?;
    let _guard = runtime.tab_lock.lock().await;
    let (target_id, session) = session_of(&runtime, params.tab_id.as_deref())?;
    
    // Send navigation command
    runtime
        .cdp
        .send_session(
            browser::cdp::page::NAVIGATE,
            serde_json::json!({ "url": params.url }),
            &session,
        )
        .await?;

    // Update tab state optimistically
    if let Ok(mut tabs) = runtime.tabs.write() {
        if let Some(tab) = tabs.get_mut(&target_id) {
            tab.url = params.url.clone();
            tab.title = String::new();
            tab.is_loading = true;
        }
    }
    browser::publish_tabs(&app, &runtime);

    // Wait for navigation to commit (FRAME_NAVIGATED for main frame)
    // This handles redirects and same-document navigation
    let nav_timeout = Duration::from_secs(30);
    let nav_start = std::time::Instant::now();
    let mut navigation_committed = false;
    let mut final_url = params.url.clone();

    while nav_start.elapsed() < nav_timeout {
        // Check if FRAME_NAVIGATED has updated the URL (main frame navigation committed)
        if let Ok(tabs) = runtime.tabs.read() {
            if let Some(tab) = tabs.get(&target_id) {
                if !tab.url.is_empty() && tab.url != "about:blank" {
                    // Check if URL has changed from initial or is a redirect
                    if tab.url != params.url || tab.url.contains(&params.url) || params.url.contains(&tab.url) {
                        final_url = tab.url.clone();
                        navigation_committed = true;
                        break;
                    }
                }
            }
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }

    if !navigation_committed {
        // Fallback: navigation might have completed very quickly or to same URL
        if let Ok(tabs) = runtime.tabs.read() {
            if let Some(tab) = tabs.get(&target_id) {
                if !tab.url.is_empty() && tab.url != "about:blank" {
                    final_url = tab.url.clone();
                }
            }
        }
    }

    // Wait for load event (LOAD_EVENT_FIRED)
    let load_timeout = Duration::from_secs(30);
    let load_start = std::time::Instant::now();
    let mut load_completed = false;

    while load_start.elapsed() < load_timeout {
        if let Ok(tabs) = runtime.tabs.read() {
            if let Some(tab) = tabs.get(&target_id) {
                if !tab.is_loading {
                    load_completed = true;
                    break;
                }
            }
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }

    if !load_completed {
        return Err(format!(
            "NAVIGATION_TIMEOUT: load event not fired within {}s for tab {}",
            load_timeout.as_secs(),
            target_id
        ));
    }

    // SPA settle period - allow time for client-side routing and hydration
    tokio::time::sleep(Duration::from_millis(500)).await;

    // Verify final URL by reading window.location.href from the active session
    let verified_url = match runtime
        .cdp
        .send_session(
            browser::cdp::runtime::EVALUATE,
            serde_json::json!({
                "expression": "window.location.href",
                "returnByValue": true
            }),
            &session,
        )
        .await
    {
        Ok(result) => {
            result
                .get("result")
                .and_then(|r| r.get("value"))
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
                .unwrap_or(final_url)
        }
        Err(_) => final_url,
    };

    // Check if navigation reached expected destination (allow redirects)
    let expected_domain = url::Url::parse(&params.url)
        .ok()
        .and_then(|u| u.host_str().map(|h| h.to_string()));
    let actual_domain = url::Url::parse(&verified_url)
        .ok()
        .and_then(|u| u.host_str().map(|h| h.to_string()));

    // For same-domain redirects, consider it success
    // For cross-domain, only succeed if we're on the expected domain or a known redirect target
    let navigation_success = match (&expected_domain, &actual_domain) {
        (Some(exp), Some(act)) => exp == act || act.ends_with(exp) || exp.ends_with(act),
        _ => true, // If we can't parse URLs, assume success
    };

    if !navigation_success {
        return Err(format!(
            "NAVIGATION_MISMATCH: expected domain {:?}, got {:?} (url: {})",
            expected_domain, actual_domain, verified_url
        ));
    }

    // Refresh tab metadata (title, history) after navigation
    browser::refresh_tab_meta(
        &app,
        &runtime.browser_id,
        &runtime.cdp,
        &runtime.tabs,
        &runtime.active_target,
        &runtime.active_generation,
        &runtime.last_tabs_emit,
        &target_id,
        &session,
    )
    .await;

    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(target_id),
        url: Some(verified_url),
        title: None,
        error: None,
    })
}

#[derive(Debug, PartialEq)]
enum HistoryMoveOutcome {
    NoHistory,
    Navigate { target_index: i64, entry_id: i64 },
}

fn history_entry_id(entry: &serde_json::Value) -> Result<i64, String> {
    let id = entry
        .get("id")
        .and_then(|v| v.as_i64())
        .ok_or_else(|| "BROWSER_HISTORY_INVALID: navigation entry has no valid integer id".to_string())?;
    if id < 0 {
        return Err(
            "BROWSER_HISTORY_INVALID: navigation entry id must be a non-negative integer".to_string(),
        );
    }
    Ok(id)
}

/// Validate a CDP `Page.getNavigationHistory` response and choose the move target.
///
/// Chrome DevTools Protocol entries expose a numeric `id` field. The previous
/// implementation looked for `entryId`, so every back/forward failed with
/// `navigation entry has no id` even when history was valid.
fn plan_history_move(
    history: &serde_json::Value,
    delta: i64,
) -> Result<HistoryMoveOutcome, String> {
    let entries = history
        .get("entries")
        .and_then(|v| v.as_array())
        .ok_or_else(|| "BROWSER_HISTORY_INVALID: navigation history has no entries array".to_string())?;
    if entries.is_empty() {
        return Ok(HistoryMoveOutcome::NoHistory);
    }
    let current = history
        .get("currentIndex")
        .and_then(|v| v.as_i64())
        .ok_or_else(|| "BROWSER_HISTORY_INVALID: currentIndex is missing or not an integer".to_string())?;
    if current < 0 || current as usize >= entries.len() {
        return Err(format!(
            "BROWSER_HISTORY_INVALID: currentIndex {current} is out of range for {} history entries",
            entries.len()
        ));
    }
    for (index, entry) in entries.iter().enumerate() {
        history_entry_id(entry).map_err(|err| format!("{err} (index {index})"))?;
    }
    let index = current
        .checked_add(delta)
        .ok_or_else(|| "BROWSER_HISTORY_INVALID: history index overflow".to_string())?;
    if index < 0 || index as usize >= entries.len() {
        return Ok(HistoryMoveOutcome::NoHistory);
    }
    let entry_id = history_entry_id(&entries[index as usize])?;
    Ok(HistoryMoveOutcome::Navigate {
        target_index: index,
        entry_id,
    })
}

/// Move back/forward in the requested or active tab's session history.
async fn history_move(
    app: &tauri::AppHandle,
    state: &State<'_, Arc<AppState>>,
    action: &str,
    tab_id: Option<&str>,
    delta: i64,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(state)?;
    let _guard = runtime.tab_lock.lock().await;
    let (target_id, session) = session_of(&runtime, tab_id)?;

    let history = runtime
        .cdp
        .send_session(
            browser::cdp::page::GET_NAVIGATION_HISTORY,
            serde_json::json!({}),
            &session,
        )
        .await
        .map_err(|e| format!("BROWSER_HISTORY_UNAVAILABLE: {e}"))?;
    let total_entries = history
        .get("entries")
        .and_then(|v| v.as_array())
        .map(|entries| entries.len() as i64)
        .unwrap_or(0);
    let outcome = plan_history_move(&history, delta)?;
    let (index, entry_id) = match outcome {
        HistoryMoveOutcome::NoHistory => {
            let direction = if action == "back" { "previous" } else { "forward" };
            return Ok(serde_json::json!({
                "ok": true,
                "status": "no_history",
                "action": action,
                "tab_id": target_id,
                "message": format!("There is no {} page in this tab.", direction),
            }));
        }
        HistoryMoveOutcome::Navigate {
            target_index,
            entry_id,
        } => (target_index, entry_id),
    };

    runtime
        .cdp
        .send_session(
            browser::cdp::page::NAVIGATE_TO_HISTORY_ENTRY,
            serde_json::json!({ "entryId": entry_id }),
            &session,
        )
        .await
        .map_err(|e| format!("BROWSER_HISTORY_NAVIGATION_FAILED: {e}"))?;

    if let Some(tab) = runtime
        .tabs
        .write()
        .unwrap_or_else(|e| e.into_inner())
        .get_mut(&target_id)
    {
        tab.is_loading = true;
        // Update history availability immediately for this tab; refresh_tab_meta
        // later re-confirms it from the live page.
        tab.can_go_back = index > 0;
        tab.can_go_forward = index + 1 < total_entries;
    }
    browser::publish_tabs(app, &runtime);

    let app2 = app.clone();
    let browser_id2 = runtime.browser_id.clone();
    let cdp2 = Arc::clone(&runtime.cdp);
    let tabs2 = Arc::clone(&runtime.tabs);
    let active2 = Arc::clone(&runtime.active_target);
    let active_gen2 = Arc::clone(&runtime.active_generation);
    let last2 = Arc::clone(&runtime.last_tabs_emit);
    let tid2 = target_id.clone();
    tokio::spawn(async move {
        tokio::time::sleep(Duration::from_millis(120)).await;
        browser::refresh_tab_meta(
            &app2,
            &browser_id2,
            &cdp2,
            &tabs2,
            &active2,
            &active_gen2,
            &last2,
            &tid2,
            &session,
        )
        .await;
    });

    Ok(serde_json::json!({
        "ok": true,
        "status": "navigated",
        "action": action,
        "tab_id": target_id,
    }))
}

#[tauri::command]
async fn browser_back(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    history_move(&app, &state, "back", tab_id.as_deref(), -1).await
}

#[tauri::command]
async fn browser_forward(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    history_move(&app, &state, "forward", tab_id.as_deref(), 1).await
}

#[tauri::command]
async fn browser_reload(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    runtime
        .cdp
        .send_session(
            browser::cdp::page::RELOAD,
            serde_json::json!({ "ignoreCache": false }),
            &session,
        )
        .await?;
    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(target_id),
        url: None,
        title: None,
        error: None,
    })
}

#[tauri::command]
async fn browser_stop(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    runtime
        .cdp
        .send_session(
            browser::cdp::page::STOP_LOADING,
            serde_json::json!({}),
            &session,
        )
        .await?;
    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(target_id),
        url: None,
        title: None,
        error: None,
    })
}

/// Evaluate JavaScript in the page context of the shared WebView2 and return
/// the serialized result. Scripts that start with `return` are wrapped in a
/// function; object/array results are JSON-serialized (never "[object Object]").
#[tauri::command]
async fn browser_evaluate(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    script: String,
    _generation: Option<u64>,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    let trimmed = script.trim();
    let has_lexical_decl = trimmed.starts_with("const ")
        || trimmed.starts_with("let ")
        || trimmed.starts_with("class ")
        || trimmed.contains("; const ")
        || trimmed.contains("; let ")
        || trimmed.contains("\nconst ")
        || trimmed.contains("\nlet ");
    let expression = if trimmed.starts_with("return") {
        format!("(function() {{\n{script}\n}})()")
    } else if has_lexical_decl {
        // Block-scope repeated `const`/`let` statements so consecutive evaluate
        // calls never throw "Identifier 'el' has already been declared".
        format!("{{\n{script}\n}}")
    } else {
        script.clone()
    };
    let result = runtime
        .cdp
        .send_session(
            browser::cdp::runtime::EVALUATE,
            serde_json::json!({
                "expression": expression,
                "returnByValue": true,
                "awaitPromise": true,
            }),
            &session,
        )
        .await?;
    if let Some(exception) = result.get("exceptionDetails") {
        let message = exception
            .get("exception")
            .and_then(|e| e.get("description"))
            .and_then(|v| v.as_str())
            .or_else(|| exception.get("text").and_then(|v| v.as_str()))
            .unwrap_or("JavaScript execution failed");
        return Err(format!("EVALUATE_ERROR: {message}"));
    }
    let value = result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    let serialized = match value {
        serde_json::Value::Null => String::new(),
        serde_json::Value::String(text) => text,
        other => other.to_string(),
    };
    Ok(serde_json::json!({
        "ok": true,
        "browser_id": runtime.browser_id,
        "tab_id": target_id,
        "result": serialized,
        "text": serialized,
    }))
}

fn png_dimensions(bytes: &[u8]) -> Result<(u32, u32), String> {
    if bytes.len() < 24 || &bytes[0..8] != b"\x89PNG\r\n\x1a\n" {
        return Err("BROWSER_CAPTURE_INVALID_PNG: screenshot payload is not a PNG".to_string());
    }
    if &bytes[12..16] != b"IHDR" {
        return Err("BROWSER_CAPTURE_INVALID_PNG: PNG has no IHDR header".to_string());
    }
    let width = u32::from_be_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]);
    let height = u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
    if width == 0 || height == 0 {
        return Err("BROWSER_CAPTURE_INVALID_PNG: PNG has zero dimensions".to_string());
    }
    Ok((width, height))
}

fn structured_capture_error(message: &str) -> String {
    let lowered = message.to_ascii_lowercase();
    if lowered.contains("timed out") || lowered.contains("timeout") {
        format!("BROWSER_CAPTURE_TIMEOUT: {message}")
    } else {
        format!("BROWSER_CAPTURE_FAILED: {message}")
    }
}

async fn read_page_metrics(
    cdp: &Arc<browser::cdp::CdpConnection>,
    session: &str,
) -> Result<serde_json::Value, String> {
    let result = cdp
        .send_session(
            browser::cdp::runtime::EVALUATE,
            serde_json::json!({
                "expression": "({ viewport_width: window.innerWidth || 0, viewport_height: window.innerHeight || 0, device_pixel_ratio: window.devicePixelRatio || 1, document_width: document.documentElement ? document.documentElement.scrollWidth : 0, document_height: document.documentElement ? document.documentElement.scrollHeight : 0, ready_state: document.readyState || '', url: location.href || '', title: document.title || '' })",
                "returnByValue": true,
            }),
            session,
        )
        .await
        .map_err(|e| format!("BROWSER_CAPTURE_METRICS_FAILED: {e}"))?;
    Ok(result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or_else(|| serde_json::json!({})))
}

/// Capture a screenshot of the shared WebView2 page and write a real PNG file.
///
/// Verifies the live viewport against optional expected dimensions, waits
/// briefly for pending navigation (`document.readyState === 'loading'`), and
/// returns the PNG dimensions, viewport metrics and saved file path. Capture
/// errors are structured so callers can tell a timeout from a viewport
/// mismatch instead of hiding it behind a longer tool deadline.
#[tauri::command]
async fn browser_screenshot(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    expected_width: Option<u32>,
    expected_height: Option<u32>,
    _generation: Option<u64>,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;

    // Wait a bounded time for a pending navigation to finish so the capture
    // targets the settled document. This never blocks the UI thread.
    let mut metrics = read_page_metrics(&runtime.cdp, &session).await?;
    for _ in 0..20 {
        let ready = metrics
            .get("ready_state")
            .and_then(|v| v.as_str())
            .unwrap_or("");
        if ready != "loading" {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
        metrics = read_page_metrics(&runtime.cdp, &session).await?;
    }
    let viewport_w = metrics
        .get("viewport_width")
        .and_then(|v| v.as_f64())
        .unwrap_or(0.0)
        .round() as u32;
    let viewport_h = metrics
        .get("viewport_height")
        .and_then(|v| v.as_f64())
        .unwrap_or(0.0)
        .round() as u32;
    if let Some(expected) = expected_width {
        if viewport_w != expected {
            return Err(format!(
                "BROWSER_CAPTURE_VIEWPORT_MISMATCH: expected width {expected}, got {viewport_w}"
            ));
        }
    }
    if let Some(expected) = expected_height {
        if viewport_h != expected {
            return Err(format!(
                "BROWSER_CAPTURE_VIEWPORT_MISMATCH: expected height {expected}, got {viewport_h}"
            ));
        }
    }

    let result = runtime
        .cdp
        .send_session(
            browser::cdp::page::CAPTURE_SCREENSHOT,
            serde_json::json!({ "format": "png" }),
            &session,
        )
        .await
        .map_err(|e| structured_capture_error(&e.to_string()))?;
    let data = result
        .get("data")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    use base64::Engine as _;
    let png_bytes = base64::engine::general_purpose::STANDARD
        .decode(data.as_bytes())
        .map_err(|e| format!("BROWSER_CAPTURE_INVALID_PNG: could not decode screenshot data: {e}"))?;
    let (image_w, image_h) = png_dimensions(&png_bytes)?;
    let dpr = metrics
        .get("device_pixel_ratio")
        .and_then(|v| v.as_f64())
        .unwrap_or(1.0);
    let expected_px_w = (viewport_w as f64 * dpr).round() as u32;
    let expected_px_h = (viewport_h as f64 * dpr).round() as u32;
    if expected_px_w > 0
        && expected_px_h > 0
        && ((image_w as i64 - expected_px_w as i64).abs() > 1
            || (image_h as i64 - expected_px_h as i64).abs() > 1)
    {
        return Err(format!(
            "BROWSER_CAPTURE_DIMENSION_MISMATCH: screenshot is {image_w}x{image_h}, expected {expected_px_w}x{expected_px_h} for viewport {viewport_w}x{viewport_h} at DPR {dpr}"
        ));
    }

    let timestamp_ms = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    let capture_dir = std::env::temp_dir().join("kryth-browser-captures");
    std::fs::create_dir_all(&capture_dir)
        .map_err(|e| format!("BROWSER_CAPTURE_WRITE_FAILED: {e}"))?;
    let mut path = capture_dir.join(format!("kryth-screenshot-{timestamp_ms}.png"));
    let mut suffix = 1;
    while path.exists() {
        path = capture_dir.join(format!("kryth-screenshot-{timestamp_ms}-{suffix}.png"));
        suffix += 1;
    }
    std::fs::write(&path, &png_bytes)
        .map_err(|e| format!("BROWSER_CAPTURE_WRITE_FAILED: {e}"))?;

    Ok(serde_json::json!({
        "ok": true,
        "browser_id": runtime.browser_id,
        "tab_id": target_id,
        "screenshot": data,
        "screenshot_path": path.to_string_lossy().to_string(),
        "screenshot_width": image_w,
        "screenshot_height": image_h,
        "screenshot_bytes": png_bytes.len(),
        "capture_timestamp_ms": timestamp_ms,
        "viewport_width": viewport_w,
        "viewport_height": viewport_h,
        "device_pixel_ratio": dpr,
        "document_width": metrics.get("document_width").and_then(|v| v.as_f64()).unwrap_or(0.0),
        "document_height": metrics.get("document_height").and_then(|v| v.as_f64()).unwrap_or(0.0),
        "ready_state": metrics.get("ready_state").and_then(|v| v.as_str()).unwrap_or(""),
        "url": metrics.get("url").and_then(|v| v.as_str()).unwrap_or(""),
        "title": metrics.get("title").and_then(|v| v.as_str()).unwrap_or(""),
    }))
}

/// Click an element by CSS selector or `@eN` reference in the shared WebView2.
#[tauri::command]
async fn browser_click(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    let css_selector = browser::selector::normalize(&selector)?;
    let doc = runtime
        .cdp
        .send_session(browser::cdp::dom::GET_DOCUMENT, serde_json::json!({}), &session)
        .await?;
    let root_node_id = doc
        .get("root")
        .and_then(|r| r.get("nodeId"))
        .and_then(|v| v.as_i64())
        .ok_or_else(|| "BROWSER_UNAVAILABLE: no document root".to_string())?;
    let node = runtime
        .cdp
        .send_session(
            browser::cdp::dom::QUERY_SELECTOR,
            serde_json::json!({ "nodeId": root_node_id, "selector": css_selector }),
            &session,
        )
        .await
        .map_err(|e| {
            let msg = e.to_string();
            if msg.to_ascii_lowercase().contains("syntax")
                || msg.to_ascii_lowercase().contains("selector")
            {
                browser::selector::lookup_error(&selector, true)
            } else {
                format!("BROWSER_CDP_ERROR: {msg}")
            }
        })?;
    let node_id = node
        .get("nodeId")
        .and_then(|v| v.as_i64())
        .filter(|id| *id > 0)
        .ok_or_else(|| browser::selector::lookup_error(&selector, false))?;
    let box_model = runtime
        .cdp
        .send_session(
            browser::cdp::dom::GET_BOX_MODEL,
            serde_json::json!({ "nodeId": node_id }),
            &session,
        )
        .await?;
    let content = box_model
        .get("model")
        .and_then(|m| m.get("content"))
        .and_then(|v| v.as_array())
        .ok_or_else(|| "BROWSER_UNAVAILABLE: invalid box model".to_string())?;
    if content.len() < 8 {
        return Err("BROWSER_UNAVAILABLE: invalid box model".to_string());
    }
    let x = (content[0].as_f64().unwrap_or(0.0) + content[2].as_f64().unwrap_or(0.0)) / 2.0;
    let y = (content[1].as_f64().unwrap_or(0.0) + content[5].as_f64().unwrap_or(0.0)) / 2.0;
    let mouse_ok = runtime
        .cdp
        .send_session(
            browser::cdp::input::DISPATCH_MOUSE_EVENT,
            serde_json::json!({ "type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1 }),
            &session,
        )
        .await
        .is_ok();
    if mouse_ok {
        let _ = runtime
            .cdp
            .send_session(
                browser::cdp::input::DISPATCH_MOUSE_EVENT,
                serde_json::json!({ "type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1 }),
                &session,
            )
            .await;
        return Ok(BrowserResult {
            ok: true,
            browser_id: Some(runtime.browser_id.clone()),
            tab_id: Some(target_id),
            url: None,
            title: None,
            error: None,
        });
    }

    let expr = format!(
        "(function(){{{helper}\nvar found=__krythFind({css}); if(found.invalid) return {{ok:false,code:'INVALID_SELECTOR'}}; var el=found.el; if(!el) return {{ok:false,code:'ELEMENT_NOT_FOUND'}}; el.scrollIntoView({{block:'center'}}); el.click(); return {{ok:true}};}})()",
        helper = browser::selector::JS_RESOLVE_HELPER,
        css = serde_json::to_string(&css_selector).unwrap_or_default(),
    );
    let result = runtime
        .cdp
        .send_session(browser::cdp::runtime::EVALUATE, serde_json::json!({"expression": expr, "returnByValue": true}), &session)
        .await?;
    let value = result.get("result").and_then(|r| r.get("value")).cloned().unwrap_or(serde_json::Value::Null);
    let ok = value.get("ok").and_then(|v| v.as_bool()).unwrap_or(false);
    if !ok {
        let invalid = value.get("code").and_then(|v| v.as_str()) == Some("INVALID_SELECTOR");
        return Err(browser::selector::lookup_error(&selector, invalid));
    }
    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(target_id),
        url: None,
        title: None,
        error: None,
    })
}

/// Fill or type text into an editable element by CSS selector or `@eN`.
#[tauri::command]
async fn browser_type(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    selector: String,
    text: String,
    clear: Option<bool>,
    _generation: Option<u64>,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    let clear = clear.unwrap_or(false);
    let action = if clear { "fill" } else { "type" };
    let css_selector = match browser::selector::normalize(&selector) {
        Ok(value) => value,
        Err(error) => {
            return Ok(serde_json::json!({
                "ok": false,
                "success": false,
                "action": action,
                "selector": selector,
                "code": "INVALID_SELECTOR",
                "error": error,
            }));
        }
    };
    let expr = format!(
        r#"(function(){{
{helper}
var found=__krythFind({css}, true);
if(found.invalid) return {{ok:false,code:'INVALID_SELECTOR',error:'Element selector is not valid CSS.'}};
var el=found.el;
if(!el) return {{ok:false,code:'ELEMENT_NOT_FOUND',error:'Element not found.'}};
var tag=(el.tagName||'').toLowerCase();
var editable=(tag==='input'||tag==='textarea'||el.isContentEditable);
if(!editable) return {{ok:false,code:'NOT_EDITABLE',error:'Element is not an editable input, textarea or contenteditable.'}};
if(el.disabled) return {{ok:false,code:'ELEMENT_DISABLED',error:'Element is disabled.'}};
if(el.readOnly) return {{ok:false,code:'ELEMENT_READONLY',error:'Element is read-only.'}};
try {{ el.focus(); }} catch(e) {{}}
var readValue=function(){{ if(tag==='input'||tag==='textarea') return el.value; return el.innerText || el.textContent || ''; }};
var current=readValue();
var next={clear} ? {text} : (current || '') + {text};
try {{
  if(tag==='input'||tag==='textarea') {{
    var proto = tag==='textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    var desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if(desc && desc.set) desc.set.call(el, next); else el.value = next;
  }} else {{
    el.textContent = next;
  }}
}} catch(e) {{
  try {{ el.value = next; }} catch(e2) {{ return {{ok:false,code:'VALUE_SET_FAILED',error:String(e)}}; }}
}}
var dispatchFailed=false;
try {{
  if(typeof InputEvent === 'function') {{
    el.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data: {clear} ? null : {text}}}));
  }} else {{
    el.dispatchEvent(new Event('input', {{bubbles:true}}));
  }}
  el.dispatchEvent(new Event('change', {{bubbles:true}}));
}} catch(e) {{ dispatchFailed=true; }}
var actual=readValue();
var verified = actual === next;
return {{ok: verified, success: verified, verified: verified, value: actual, expected: next, dispatchFailed: dispatchFailed, code: verified ? '' : 'VALUE_NOT_APPLIED', error: verified ? '' : (dispatchFailed ? 'Input events could not be dispatched.' : 'Value did not match after update.')}};
}})()"#,
        helper = browser::selector::JS_RESOLVE_HELPER,
        css = serde_json::to_string(&css_selector).unwrap_or_default(),
        clear = if clear { "true" } else { "false" },
        text = serde_json::to_string(&text).unwrap_or_default(),
    );
    let result = runtime
        .cdp
        .send_session(browser::cdp::runtime::EVALUATE, serde_json::json!({"expression": expr, "returnByValue": true}), &session)
        .await?;
    if let Some(exception) = result.get("exceptionDetails") {
        let message = exception
            .get("text")
            .and_then(|v| v.as_str())
            .unwrap_or("JavaScript execution failed");
        return Ok(serde_json::json!({
            "ok": false, "success": false, "action": action, "selector": selector,
            "code": "EVALUATE_ERROR", "error": format!("{action} failed: {message}"),
        }));
    }
    let value = result
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    let ok = value.get("ok").and_then(|v| v.as_bool()).unwrap_or(false);
    let mut object = value.as_object().cloned().unwrap_or_default();
    object.insert("ok".to_string(), serde_json::json!(ok));
    object.insert("success".to_string(), serde_json::json!(ok));
    object.insert("action".to_string(), serde_json::json!(action));
    object.insert("selector".to_string(), serde_json::json!(selector));
    object.insert("tab_id".to_string(), serde_json::json!(target_id));
    if !ok {
        let code = object
            .get("code")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let fallback = if code == "INVALID_SELECTOR" {
            browser::selector::lookup_error(&selector, true)
        } else if code == "ELEMENT_NOT_FOUND" {
            browser::selector::lookup_error(&selector, false)
        } else {
            format!("{action} failed for {selector}.")
        };
        if object
            .get("error")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .is_none()
        {
            object.insert("error".to_string(), serde_json::json!(fallback));
        }
    }
    Ok(serde_json::Value::Object(object))
}

/// Scroll the page in the shared WebView2.
#[tauri::command]
async fn browser_scroll(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    direction: String,
    amount: i64,
    _generation: Option<u64>,
) -> Result<BrowserResult, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    let (dx, dy) = match direction.as_str() {
        "up" => (0.0, -(amount as f64)),
        "down" => (0.0, amount as f64),
        "left" => (-(amount as f64), 0.0),
        "right" => (amount as f64, 0.0),
        "top" => (0.0, 0.0),
        "bottom" => (0.0, 0.0),
        _ => (0.0, amount as f64),
    };
    if direction == "top" {
        runtime
            .cdp
            .send_session(
                browser::cdp::runtime::EVALUATE,
                serde_json::json!({ "expression": "window.scrollTo(0, 0)" }),
                &session,
            )
            .await?;
    } else if direction == "bottom" {
        runtime
            .cdp
            .send_session(
                browser::cdp::runtime::EVALUATE,
                serde_json::json!({ "expression": "window.scrollTo(0, document.body.scrollHeight)" }),
                &session,
            )
            .await?;
    } else {
        runtime
            .cdp
            .send_session(
                browser::cdp::input::DISPATCH_MOUSE_EVENT,
                serde_json::json!({
                    "type": "mouseWheel",
                    "x": 100.0,
                    "y": 100.0,
                    "deltaX": dx,
                    "deltaY": dy,
                }),
                &session,
            )
            .await?;
    }
    Ok(BrowserResult {
        ok: true,
        browser_id: Some(runtime.browser_id.clone()),
        tab_id: Some(target_id),
        url: None,
        title: None,
        error: None,
    })
}

/// Get page content (rendered DOM) from the shared WebView2.
#[tauri::command]
async fn browser_get_content(
    state: State<'_, Arc<AppState>>,
    browser_id: String,
    tab_id: Option<String>,
    _generation: Option<u64>,
) -> Result<serde_json::Value, String> {
    let runtime = runtime_of(&state)?;
    validate_generation(&runtime, _generation)?;
    let _ = &browser_id;
    let (target_id, session) = session_of(&runtime, tab_id.as_deref())?;
    let result = runtime
        .cdp
        .send_session(
            browser::cdp::runtime::EVALUATE,
            serde_json::json!({
                "expression": "document.body ? document.body.innerHTML : document.documentElement.outerHTML",
                "returnByValue": true,
            }),
            &session,
        )
        .await?;
    let html = result
        .get("result")
        .and_then(|r| r.get("value"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    Ok(serde_json::json!({
        "ok": true,
        "browser_id": runtime.browser_id,
        "tab_id": target_id,
        "content": html,
    }))
}

/// Run a closure on Tauri's UI thread and await its result.
///
/// WebView2 `ShowWindow`/`SetIsVisible` calls must run on the window's
/// message-loop thread (Tauri's UI thread). Doing them on a tokio worker can
/// deadlock or corrupt window state.
async fn run_on_main_thread<T, F>(window: &tauri::Window, f: F) -> Result<T, String>
where
    T: Send + 'static,
    F: FnOnce() -> T + Send + 'static,
{
    let (tx, rx) = tokio::sync::oneshot::channel();
    window
        .run_on_main_thread(move || {
            let _ = tx.send(f());
        })
        .map_err(|e| format!("Could not reach the UI thread: {}", e))?;
    rx.await
        .map_err(|_| "UI thread task was cancelled".to_string())
}

/// Report the panel surface rectangle so the child WebView2 can be moved,
/// resized and shown/hidden inside it. Called by the React surface on mount,
/// resize and visibility changes (no polling loop).
///
/// `params.rect` is in CSS pixels relative to the WebView viewport, which
/// fills the window client area. Child windows are positioned in parent
/// client coordinates, so scale only — do NOT add the window's screen origin.
#[tauri::command]
async fn browser_set_surface(
    window: tauri::Window,
    state: State<'_, Arc<AppState>>,
    params: SurfaceParams,
) -> Result<(), String> {
    // React can report the surface from the start effect, a ResizeObserver
    // and a visibility change at the same time. Serialize so only the first
    // caller creates the surface and subsequent reports just update bounds.
    let _surface_guard = state.browser_surface_lock.lock().await;
    let runtime = runtime_of(&state)?;
    let scale = params.scale.unwrap_or_else(|| window.scale_factor().unwrap_or(1.0));

    // React reports CSS (logical) pixels plus scale = devicePixelRatio; convert
    // to physical pixels for SetWindowPos.
    let mut x = (params.rect.x * scale).round() as i32;
    let mut y = (params.rect.y * scale).round() as i32;
    let mut width = (params.rect.width * scale).round().max(1.0) as i32;
    let mut height = (params.rect.height * scale).round().max(1.0) as i32;
    let visible = params.visible;
    let force = params.force;

    // A hidden pane is parked at minimal bounds: a hidden WebView2 kept at
    // full panel size can still peek over sibling chrome at the native
    // z-order level.
    if !visible {
        width = 1;
        height = 1;
    }

    // Clamp to the main window's client area so the WebView2 can never
    // overflow over the sidebar, navbar or outside the window, even when the
    // React surface report races the first layout pass.
    let client_size = window
        .inner_size()
        .map(|size| (size.width as i32, size.height as i32))
        .unwrap_or((0, 0));
    if client_size.0 > 0 && client_size.1 > 0 {
        width = width.clamp(1, client_size.0);
        height = height.clamp(1, client_size.1);
        x = x.clamp(0, (client_size.0 - width).max(0));
        y = y.clamp(0, (client_size.1 - height).max(0));
    } else {
        x = x.max(0);
        y = y.max(0);
    }

    // Never position or size a zero-dimension surface.
    if width < 1 || height < 1 {
        return Ok(());
    }

    {
        let mut last = runtime
            .last_surface
            .lock()
            .map_err(|_| "Browser surface state unavailable".to_string())?;
        if *last == Some((x, y, width, height, visible)) && !force {
            return Ok(());
        }
        *last = Some((x, y, width, height, visible));
    }

    // Reposition every tab pane at the new rect and show only the active
    // one (all panes are hidden when the surface is invisible).
    sync_pane_surface(&window, &runtime).await
}

/// Tear down the shared browser: close the child WebView2, release its handle,
/// remove the persistent profile directory and forget the runtime.
///
/// `webview.close()` runs on the UI thread so `dispatcher.close()` succeeds and
/// `on_webview_close` releases the webview label, allowing a new child webview
/// with the same label to be created later.
async fn shutdown_browser(app: &AppHandle, state: &AppState) {
    let runtime = state
        .browser_runtime
        .write()
        .ok()
        .and_then(|mut slot| slot.take());
    let Some(runtime) = runtime else {
        return;
    };

    // Close every tab pane on the UI thread and reclaim the boxed handles.
    // Running on the UI thread ensures ShowWindow/SetIsVisible and the
    // dispatcher close message are handled correctly, which releases each
    // webview label so `add_child` can reuse it later.
    let panes: Vec<PaneHandle> = runtime
        .panes
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .drain()
        .map(|(_, handle)| handle)
        .collect();
    if !panes.is_empty() {
        if let Some(window) = app.get_window("main") {
            let _ = run_on_main_thread(&window, move || {
                for pane in panes {
                    let webview = unsafe { Box::from_raw(pane.ptr as *mut Webview) };
                    let _ = webview.close();
                }
            })
            .await;
        } else {
            // No window to close on: still reclaim the boxed handles.
            for pane in panes {
                drop(unsafe { Box::from_raw(pane.ptr as *mut Webview) });
            }
        }
    }

    let _ = std::fs::remove_dir_all(&runtime.user_data_dir);
}

#[tauri::command]
async fn browser_destroy(
    app: tauri::AppHandle,
    state: State<'_, Arc<AppState>>,
    browser_id: String,
) -> Result<(), String> {
    let runtime = runtime_of(&state)?;
    if runtime.browser_id != browser_id {
        return Err("Unknown browser instance".to_string());
    }
    shutdown_browser(&app, &state).await;
    Ok(())
}

// ── End Browser Commands ──────────────────────────────────────────

// ── Attachment Commands ───────────────────────────────────────────
// The native layer is the authority for file paths. React receives only
// opaque scoped handles and metadata, never unrestricted path access.

#[tauri::command]
async fn pick_files(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    default_path: Option<String>,
) -> Result<attachments::PickFilesResult, String> {
    let state = state.inner().clone();
    tokio::task::spawn_blocking(move || {
        // Deliberately no extension or MIME filter: every file type is allowed.
        let mut builder = app.dialog().file();
        if let Some(dir) = default_path
            .as_deref()
            .map(str::trim)
            .filter(|value| !value.is_empty())
        {
            if Path::new(dir).is_dir() {
                builder = builder.set_directory(dir);
            }
        }
        let mut result = attachments::PickFilesResult::default();
        if let Some(files) = builder.blocking_pick_files() {
            for file in files {
                let path_buf = match file.into_path() {
                    Ok(path) => path,
                    Err(err) => {
                        result.errors.push(attachments::PickError {
                            name: String::new(),
                            error: format!("Unsupported selected file path: {err}"),
                        });
                        continue;
                    }
                };
                let display_name = path_buf
                    .file_name()
                    .map(|name| name.to_string_lossy().to_string())
                    .unwrap_or_else(|| "file".to_string());
                match state.attachments.register_path(&path_buf) {
                    Ok(info) => result.attachments.push(info),
                    Err(error) => result.errors.push(attachments::PickError {
                        name: display_name,
                        error,
                    }),
                }
            }
        }
        Ok(result)
    })
    .await
    .map_err(|err| format!("File picker task failed: {err}"))?
}

#[tauri::command]
async fn inspect_file(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
) -> Result<attachments::AttachmentInfo, String> {
    let state = state.inner().clone();
    run_blocking("inspect_file", move || {
        state.attachments.inspect(&attachment_id)
    })
    .await
}

#[tauri::command]
async fn validate_file(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
) -> Result<attachments::AttachmentValidation, String> {
    let state = state.inner().clone();
    run_blocking("validate_file", move || {
        Ok(state.attachments.validate(&attachment_id))
    })
    .await
}

#[tauri::command]
async fn get_file_metadata(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
) -> Result<attachments::AttachmentInfo, String> {
    let state = state.inner().clone();
    run_blocking("get_file_metadata", move || {
        state.attachments.get_metadata(&attachment_id)
    })
    .await
}

#[tauri::command]
async fn read_file_chunk(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
    offset: u64,
    length: u32,
) -> Result<attachments::AttachmentChunk, String> {
    let state = state.inner().clone();
    run_blocking("read_file_chunk", move || {
        state.attachments.read_chunk(&attachment_id, offset, length)
    })
    .await
}

#[tauri::command]
async fn release_attachment(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
) -> Result<bool, String> {
    let state = state.inner().clone();
    run_blocking("release_attachment", move || {
        state.attachments.release(&attachment_id)
    })
    .await
}

#[tauri::command]
async fn attachment_stage_begin(
    state: State<'_, Arc<AppState>>,
    name: String,
    mime_type: Option<String>,
    size_bytes: u64,
    checksum: Option<String>,
) -> Result<attachments::StagedAttachment, String> {
    let state = state.inner().clone();
    run_blocking("attachment_stage_begin", move || {
        state.attachments.stage_begin(
            &name,
            mime_type.as_deref().unwrap_or(""),
            size_bytes,
            checksum.as_deref(),
        )
    })
    .await
}

#[tauri::command]
async fn attachment_stage_chunk(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
    offset: u64,
    data_base64: String,
) -> Result<u64, String> {
    let state = state.inner().clone();
    run_blocking("attachment_stage_chunk", move || {
        state
            .attachments
            .stage_chunk(&attachment_id, offset, &data_base64)
    })
    .await
}

#[tauri::command]
async fn attachment_stage_finish(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
) -> Result<attachments::AttachmentInfo, String> {
    let state = state.inner().clone();
    run_blocking("attachment_stage_finish", move || {
        state.attachments.stage_finish(&attachment_id)
    })
    .await
}

#[tauri::command]
async fn attachment_stage_abort(
    state: State<'_, Arc<AppState>>,
    attachment_id: String,
) -> Result<bool, String> {
    let state = state.inner().clone();
    run_blocking("attachment_stage_abort", move || {
        state.attachments.stage_abort(&attachment_id)
    })
    .await
}

// ── End Attachment Commands ───────────────────────────────────────

#[cfg_attr(mobile, tauri::mobile_entry_point)]
/// Guard the main webview against navigating to external URLs: any top-level
/// navigation to an http(s) URL that is not the app's own origin is cancelled.
/// The child browser webview (label `kryth-browser-pane-*`) is exempt because
/// it is driven by CDP.
fn is_allowed_main_navigation(url: &tauri::Url) -> bool {
    let scheme = url.scheme();
    if scheme == "tauri" || scheme == "asset" || scheme == "file" || scheme == "about" {
        return true;
    }
    if (scheme == "http" || scheme == "https")
        && url.host_str().is_some_and(|host| {
            matches!(
                host,
                "localhost" | "127.0.0.1" | "tauri.localhost" | "asset.localhost"
            )
        })
    {
        return true;
    }
    false
}

fn navigation_guard_plugin<R: tauri::Runtime>() -> tauri::plugin::TauriPlugin<R> {
    tauri::plugin::Builder::new("kryth-nav-guard")
        .on_navigation(|webview, url| {
            if webview.label().starts_with("kryth-browser-pane") {
                return true;
            }
            is_allowed_main_navigation(url)
        })
        .build()
}

fn init_startup_logging() {
    use tracing_subscriber::prelude::*;
    let filter = tracing_subscriber::EnvFilter::try_from_default_env()
        .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info"));

    let log_file = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .map(|base| base.join("com.kryth.desktop").join("logs").join("startup.log"))
        .and_then(|path| {
            if let Some(parent) = path.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            // Keep startup.log bounded (truncate if > 1 MB).
            let truncate = std::fs::metadata(&path)
                .map(|m| m.len() > 1_048_576)
                .unwrap_or(false);
            std::fs::OpenOptions::new()
                .create(true)
                .write(true)
                .append(!truncate)
                .truncate(truncate)
                .open(&path)
                .ok()
        });

    let stdout_layer = tracing_subscriber::fmt::layer().with_target(true);
    if let Some(file) = log_file {
        let file_mutex = std::sync::Mutex::new(file);
        let file_layer = tracing_subscriber::fmt::layer()
            .with_ansi(false)
            .with_target(true)
            .with_writer(file_mutex);
        let _ = tracing_subscriber::registry()
            .with(filter)
            .with(stdout_layer)
            .with(file_layer)
            .try_init();
    } else {
        let _ = tracing_subscriber::registry()
            .with(filter)
            .with(stdout_layer)
            .try_init();
    }
}

pub fn run() {
    let app_started = std::time::Instant::now();
    init_startup_logging();
    tracing::info!("KRYTH Desktop starting (version={})", env!("CARGO_PKG_VERSION"));

    let app_state = Arc::new(AppState::default());
    tracing::info!(
        "startup.milestone trace_id={} milestone=app_state_ready elapsed_ms={}",
        app_state.startup_trace_id,
        app_state.startup_started.elapsed().as_millis()
    );
    let cleanup_state = Arc::clone(&app_state);
    let drag_state = Arc::clone(&app_state);

    tauri::Builder::default()
        // OS-level drag/drop: Rust registers dropped paths itself so React
        // never gets an API that accepts arbitrary filesystem paths.
        .on_window_event(move |window, event| {
            if let tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event {
                let mut result = attachments::PickFilesResult::default();
                for path in paths {
                    let display_name = path
                        .file_name()
                        .map(|name| name.to_string_lossy().to_string())
                        .unwrap_or_else(|| "file".to_string());
                    match drag_state.attachments.register_path(path) {
                        Ok(info) => result.attachments.push(info),
                        Err(error) => result.errors.push(attachments::PickError {
                            name: display_name,
                            error,
                        }),
                    }
                }
                let _ = window.app_handle().emit("attachments-dropped", &result);
            }
        })
        // No browser launch at startup: Edge/Patchright starts lazily only
        // when the user opens the Browser panel or an agent runs a browser tool.
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_process::init())
        .plugin(navigation_guard_plugin())
        .setup(move |app| {
            let resource_dir = app.path().resource_dir().ok();
            let sidecar_exists = resource_dir
                .as_ref()
                .map(|d| d.join("binaries").join("kryth-bridge-x86_64-pc-windows-msvc.exe").exists())
                .unwrap_or(false);
            tracing::info!(
                "Tauri setup complete elapsed_ms={} sidecar_present={}",
                app_started.elapsed().as_millis(),
                sidecar_exists
            );
            Ok(())
        })
        .manage(app_state)
        .invoke_handler(tauri::generate_handler![
            record_startup_milestone,
            get_default_workspace,
            start_bridge,
            stop_bridge,
            restart_bridge,
            get_bridge_status,
            bridge_connect,
            bridge_send,
            bridge_disconnect,
            workspace_list_dir,
            workspace_read_file,
            workspace_read_file_base64,
            workspace_write_file,
            workspace_create_file,
            workspace_create_dir,
            workspace_rename,
            workspace_delete,
            workspace_search,
            workspace_run_tests,
            git_status,
            git_diff,
            git_stage,
            git_unstage,
            git_commit,
            git_discard,
            worktree_list,
            worktree_create,
            worktree_diff,
            worktree_merge,
            worktree_cherry_pick,
            worktree_remove,
            worktree_cleanup_all,
            terminal_spawn,
            terminal_write,
            terminal_resize,
            terminal_kill,
            clipboard::clipboard_write_text,
            open_external_url,
            open_path,
            get_local_extension_bundle,
            runtimes_list_manifest,
            runtimes_list_installed,
            runtimes_install,
            runtimes_remove,
            runtimes_health_check,
            runtimes_env_vars,
            runtimes_bin_paths,
            runtimes_detect,
            hub_fetch_catalog,
            hub_fetch_registry,
            hub_fetch_registry_detail,
            hub_create_installation,
            hub_update_installation,
            hub_approve_installation,
            hub_cancel_installation,
            hub_retry_installation,
            hub_rollback_installation,
            hub_list_installations,
            browser_create,
            browser_ensure_ready,
            browser_get_cdp_endpoint,
            browser_navigate,
            browser_list_tabs,
            browser_new_tab,
            browser_close_tab,
            browser_switch_tab,
            browser_back,
            browser_forward,
            browser_reload,
            browser_stop,
            browser_evaluate,
            browser_screenshot,
            browser_click,
            browser_type,
            browser_scroll,
            browser_get_content,
            browser::actions::browser_hover,
            browser::actions::browser_double_click,
            browser::actions::browser_press,
            browser::actions::browser_wait,
            browser::actions::browser_wait_for,
            browser::actions::browser_select_option,
            browser::actions::browser_focus,
            browser::actions::browser_get_elements,
            browser::actions::browser_get_accessibility_tree,
            browser::actions::browser_get_computed_styles,
            browser::actions::browser_element_screenshot,
            browser::actions::browser_verify,
            browser::actions::browser_resize_viewport,
            browser::actions::browser_upload_file_native,
            browser::picker::browser_picker_start,
            browser::picker::browser_picker_cancel,
            browser::hybrid::browser_set_interaction_owner,
            browser::hybrid::browser_snapshot_structured,
            browser::hybrid::browser_mouse_move,
            browser::hybrid::browser_mouse_click,
            browser::hybrid::browser_mouse_scroll,
            browser::hybrid::browser_mouse_drag,
            browser::hybrid::browser_scroll_to,
            browser::hybrid::browser_wait_network_idle,
            browser::hybrid::browser_probe_dom,
            browser::hybrid::browser_hover_ref,
            browser::hybrid::browser_double_click_ref,
            browser::hybrid::browser_handle_dialog,
            browser::hybrid::browser_get_ax_elements,
            browser::hybrid::browser_click_ax_node,
            browser::hybrid::browser_list_frames,
            browser::hybrid::browser_extract_frame_elements,
            browser::hybrid::browser_click_frame_ref,
            browser::hybrid::browser_get_cookies,
            browser::hybrid::browser_set_cookies,
            browser::hybrid::browser_delete_cookies,
            browser::hybrid::browser_get_storage,
            browser::hybrid::browser_set_storage,
            browser::hybrid::browser_remove_storage,
            browser::hybrid::browser_type_text,
            browser::hybrid::browser_press_key,
            browser::hybrid::browser_click_ref,
            browser::hybrid::browser_screenshot_som,
            browser_set_surface,
            browser_destroy,
            pick_files,
            inspect_file,
            validate_file,
            get_file_metadata,
            read_file_chunk,
            release_attachment,
            attachment_stage_begin,
            attachment_stage_chunk,
            attachment_stage_finish,
            attachment_stage_abort,
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(move |_app_handle, event| {
            if let tauri::RunEvent::Exit = event {
                let state = Arc::clone(&cleanup_state);
                let worktree_root = state.cwd.try_lock().ok().and_then(|g| g.clone());
                state.terminal_manager.kill_all();
                state.attachments.cleanup();
                tauri::async_runtime::block_on(async move {
                    shutdown_browser(&_app_handle, &state).await;
                    let _lifecycle = state.bridge_lifecycle.lock().await;
                    cancel_watchdog(&state).await;
                    let _ = stop_bridge_inner(state.clone()).await;
                    if let Some(root) = worktree_root {
                        let _ = run_blocking("worktree_cleanup_all", move || {
                            git::worktree_cleanup_all(&root)
                        })
                        .await;
                    }
                });
            }
        });
}

#[cfg(test)]
mod history_tests {
    use super::{plan_history_move, png_dimensions, HistoryMoveOutcome};
    use serde_json::json;

    fn history(current: i64, entries: &[(i64, &str)]) -> serde_json::Value {
        let items: Vec<serde_json::Value> = entries
            .iter()
            .map(|(id, url)| json!({"id": id, "url": url, "title": *url, "transitionType": "link"}))
            .collect();
        json!({"currentIndex": current, "entries": items})
    }

    #[test]
    fn first_page_back_reports_no_history() {
        let h = history(0, &[(1, "http://a.test/"), (2, "http://b.test/")]);
        assert_eq!(plan_history_move(&h, -1).unwrap(), HistoryMoveOutcome::NoHistory);
    }

    #[test]
    fn multiple_page_back_uses_cdp_numeric_id() {
        let h = history(2, &[(1, "http://a.test/"), (5, "http://b.test/"), (9, "http://c.test/")]);
        assert_eq!(
            plan_history_move(&h, -1).unwrap(),
            HistoryMoveOutcome::Navigate { target_index: 1, entry_id: 5 }
        );
    }

    #[test]
    fn forward_after_back_targets_next_entry() {
        let h = history(1, &[(1, "http://a.test/"), (5, "http://b.test/"), (9, "http://c.test/")]);
        assert_eq!(
            plan_history_move(&h, 1).unwrap(),
            HistoryMoveOutcome::Navigate { target_index: 2, entry_id: 9 }
        );
    }

    #[test]
    fn redirected_navigation_uses_actual_entry_ids() {
        let h = history(1, &[(3, "http://a.test/"), (7, "http://b.test/redirected"), (11, "http://c.test/")]);
        assert_eq!(
            plan_history_move(&h, -1).unwrap(),
            HistoryMoveOutcome::Navigate { target_index: 0, entry_id: 3 }
        );
        assert_eq!(
            plan_history_move(&h, 1).unwrap(),
            HistoryMoveOutcome::Navigate { target_index: 2, entry_id: 11 }
        );
    }

    #[test]
    fn repeated_back_and_forward_steps_are_consistent() {
        let entries = [(1, "http://a.test/"), (2, "http://b.test/"), (3, "http://c.test/"), (4, "http://d.test/")];
        let mut index = 3i64;
        for expected in [2i64, 1, 2, 3, 2] {
            let h = history(index, &entries);
            if expected > index {
                let outcome = plan_history_move(&h, 1).unwrap();
                match outcome {
                    HistoryMoveOutcome::Navigate { target_index, entry_id } => {
                        assert_eq!(target_index, expected);
                        assert_eq!(entry_id, expected + 1);
                        index = target_index;
                    }
                    other => panic!("unexpected {other:?}"),
                }
            } else {
                let outcome = plan_history_move(&h, -1).unwrap();
                match outcome {
                    HistoryMoveOutcome::Navigate { target_index, entry_id } => {
                        assert_eq!(target_index, expected);
                        assert_eq!(entry_id, expected + 1);
                        index = target_index;
                    }
                    other => panic!("unexpected {other:?}"),
                }
            }
        }
    }

    #[test]
    fn tabs_keep_independent_history_plans() {
        let tab_a = history(1, &[(10, "http://a1.test/"), (20, "http://a2.test/")]);
        let tab_b = history(0, &[(30, "http://b1.test/"), (40, "http://b2.test/"), (50, "http://b3.test/")]);
        assert_eq!(
            plan_history_move(&tab_a, -1).unwrap(),
            HistoryMoveOutcome::Navigate { target_index: 0, entry_id: 10 }
        );
        assert_eq!(plan_history_move(&tab_b, -1).unwrap(), HistoryMoveOutcome::NoHistory);
        assert_eq!(
            plan_history_move(&tab_b, 1).unwrap(),
            HistoryMoveOutcome::Navigate { target_index: 1, entry_id: 40 }
        );
    }

    #[test]
    fn malformed_history_returns_structured_error() {
        let missing_id = json!({"currentIndex": 0, "entries": [{"url": "http://a.test/"}]});
        assert!(plan_history_move(&missing_id, 1).unwrap_err().contains("BROWSER_HISTORY_INVALID"));
        let bad_id = json!({"currentIndex": 0, "entries": [{"id": -1, "url": "http://a.test/"}]});
        assert!(plan_history_move(&bad_id, 1).unwrap_err().contains("BROWSER_HISTORY_INVALID"));
        let bad_index = json!({"currentIndex": 5, "entries": [{"id": 1}]});
        assert!(plan_history_move(&bad_index, -1).unwrap_err().contains("BROWSER_HISTORY_INVALID"));
        let no_index = json!({"entries": [{"id": 1}]});
        assert!(plan_history_move(&no_index, -1).unwrap_err().contains("BROWSER_HISTORY_INVALID"));
    }

    #[test]
    fn png_dimensions_reads_ihdr_and_rejects_invalid_payload() {
        let mut png = vec![0u8; 24];
        png[0..8].copy_from_slice(b"\x89PNG\r\n\x1a\n");
        png[12..16].copy_from_slice(b"IHDR");
        png[16..20].copy_from_slice(&1024u32.to_be_bytes());
        png[20..24].copy_from_slice(&768u32.to_be_bytes());
        assert_eq!(png_dimensions(&png).unwrap(), (1024, 768));
        assert!(png_dimensions(b"not a png").unwrap_err().contains("INVALID_PNG"));
    }

    #[test]
    fn navigation_guard_allows_tauri_localhost_and_blocks_external_origins() {
        let allowed = [
            "http://tauri.localhost/",
            "https://tauri.localhost/index.html",
            "http://asset.localhost/favicon-32x32.png",
            "http://localhost:1420/",
            "http://127.0.0.1:54321/",
            "tauri://localhost",
            "asset://localhost/file.js",
            "about:blank",
        ];
        for raw in allowed {
            let url = tauri::Url::parse(raw).unwrap();
            assert!(
                super::is_allowed_main_navigation(&url),
                "expected allowed URL: {raw}"
            );
        }
        let blocked = [
            "https://example.com/",
            "http://evil.com/",
            "https://tauri.localhost.evil.com/",
            "javascript:alert(1)",
        ];
        for raw in blocked {
            let url = tauri::Url::parse(raw).unwrap();
            assert!(
                !super::is_allowed_main_navigation(&url),
                "expected blocked URL: {raw}"
            );
        }
    }
}
