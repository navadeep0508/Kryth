use crate::runtimes;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager};
use tauri_plugin_shell::ShellExt;

#[derive(Debug, Clone, Deserialize)]
pub struct DiscoveryFile {
    pub port: u16,
    #[serde(alias = "serviceToken")]
    pub token: String,
    pub pid: u32,
    #[serde(alias = "serviceEpoch")]
    pub service_epoch: String,
    #[serde(alias = "startedAt")]
    pub started_at: String,
    pub protocol: String,
    #[serde(default)]
    pub status: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct BridgeInfo {
    pub port: u16,
    pub pid: u32,
    pub service_epoch: String,
    pub started_at: String,
    pub protocol: String,
}

impl From<&DiscoveryFile> for BridgeInfo {
    fn from(discovery: &DiscoveryFile) -> Self {
        Self {
            port: discovery.port,
            pid: discovery.pid,
            service_epoch: discovery.service_epoch.clone(),
            started_at: discovery.started_at.clone(),
            protocol: discovery.protocol.clone(),
        }
    }
}

#[derive(Debug, Deserialize)]
struct HealthResponse {
    status: String,
    pid: u32,
    #[serde(alias = "serviceEpoch")]
    service_epoch: String,
    protocol: String,
}

enum HealthCheckOutcome {
    Ready,
    Failed,
    Pending,
}

/// Public classification of a `/health` response for diagnostics and tests.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HealthState {
    Starting,
    Healthy,
    Failed,
    Pending,
}

pub fn classify_health_state(response: &[u8], discovery: &DiscoveryFile) -> HealthState {
    let Ok(response) = std::str::from_utf8(response) else {
        return HealthState::Pending;
    };
    let Some((headers, body)) = response.split_once("\r\n\r\n") else {
        return HealthState::Pending;
    };
    let Some(status_line) = headers.lines().next() else {
        return HealthState::Pending;
    };
    if !(status_line.starts_with("HTTP/1.1 200 ") || status_line.starts_with("HTTP/1.0 200 ")) {
        return HealthState::Pending;
    }
    let Ok(health) = serde_json::from_str::<HealthResponse>(body) else {
        return HealthState::Pending;
    };
    if health.pid != discovery.pid
        || health.service_epoch != discovery.service_epoch
        || health.protocol != discovery.protocol
    {
        return HealthState::Pending;
    }
    match health.status.as_str() {
        "ready" => HealthState::Healthy,
        "starting" => HealthState::Starting,
        "failed" => HealthState::Failed,
        _ => HealthState::Pending,
    }
}

fn evaluate_health_response(response: &[u8], discovery: &DiscoveryFile) -> HealthCheckOutcome {
    let Ok(response) = std::str::from_utf8(response) else {
        return HealthCheckOutcome::Pending;
    };
    let Some((headers, body)) = response.split_once("\r\n\r\n") else {
        return HealthCheckOutcome::Pending;
    };
    let Some(status_line) = headers.lines().next() else {
        return HealthCheckOutcome::Pending;
    };
    if !(status_line.starts_with("HTTP/1.1 200 ") || status_line.starts_with("HTTP/1.0 200 ")) {
        return HealthCheckOutcome::Pending;
    }
    let Ok(health) = serde_json::from_str::<HealthResponse>(body) else {
        return HealthCheckOutcome::Pending;
    };
    if health.pid != discovery.pid
        || health.service_epoch != discovery.service_epoch
        || health.protocol != discovery.protocol
    {
        return HealthCheckOutcome::Pending;
    }
    match health.status.as_str() {
        "ready" => HealthCheckOutcome::Ready,
        "starting" => HealthCheckOutcome::Pending,
        "failed" => HealthCheckOutcome::Failed,
        _ => HealthCheckOutcome::Pending,
    }
}

#[cfg(test)]
fn health_matches_discovery(response: &[u8], discovery: &DiscoveryFile) -> bool {
    matches!(
        evaluate_health_response(response, discovery),
        HealthCheckOutcome::Ready
    )
}

#[cfg_attr(not(test), allow(dead_code))]
fn tasklist_output_has_pid(output: &str, pid: u32) -> bool {
    output.lines().any(|line| {
        let mut columns = line.split(',');
        let _image = columns.next();
        columns
            .next()
            .map(|value| value.trim().trim_matches('"') == pid.to_string())
            .unwrap_or(false)
    })
}

pub fn discovery_path(data_root: &str) -> PathBuf {
    PathBuf::from(data_root).join("bridge.discovery.json")
}

pub fn lock_path(data_root: &str) -> PathBuf {
    PathBuf::from(data_root).join("bridge.lock")
}

pub fn cleanup_discovery(data_root: &str) {
    for path in [discovery_path(data_root), lock_path(data_root)] {
        if let Err(err) = std::fs::remove_file(&path) {
            if err.kind() != std::io::ErrorKind::NotFound {
                tracing::warn!(
                    "Failed to remove stale bridge file {}: {}",
                    path.display(),
                    err
                );
            }
        }
    }
}

pub fn read_discovery(data_root: &str) -> Result<DiscoveryFile, String> {
    let path = discovery_path(data_root);
    let content = std::fs::read_to_string(&path)
        .map_err(|e| format!("Cannot read discovery file at {}: {}", path.display(), e))?;
    serde_json::from_str(&content).map_err(|e| format!("Cannot parse discovery file: {}", e))
}

/// Parse the structured ready line the Python bridge writes on stdout.
///
/// The line is expected to be a complete JSON object like
/// `{"port":54067,"type":"bridge_listening",...}`. If the Tauri shell splits
/// stdout into partial chunks we fall back to a lenient regex-style extraction
/// so a truncated digit stream never produces a wrong port (e.g. `6` from
/// `54067`).
pub fn parse_listening_port(line: &str) -> Option<u16> {
    let trimmed = line.trim();
    // Fast path: complete JSON object.
    if let Ok(value) = serde_json::from_str::<serde_json::Value>(trimmed) {
        return value
            .get("port")
            .and_then(|port| port.as_u64())
            .and_then(|port| u16::try_from(port).ok());
    }
    // Lenient fallback: extract `"port":<digits>` even from truncated output.
    let port_key = "\"port\":";
    if let Some(start) = trimmed.find(port_key) {
        let after = &trimmed[start + port_key.len()..];
        let mut digits = String::new();
        for ch in after.chars() {
            if ch.is_ascii_digit() {
                digits.push(ch);
            } else {
                break;
            }
        }
        if !digits.is_empty() {
            return digits
                .parse::<u32>()
                .ok()
                .and_then(|p| u16::try_from(p).ok());
        }
    }
    None
}

pub fn respawn_backoff_seconds(attempt: u32) -> u64 {
    let base = 2u64.saturating_pow(attempt.min(5));
    base.min(30)
}

pub fn should_retry_respawn(attempt: u32, max_attempts: u32) -> bool {
    attempt < max_attempts
}

pub fn should_trigger_watchdog_respawn(
    alive: bool,
    healthy: bool,
    consecutive_unresponsive: u32,
) -> bool {
    if !alive {
        return true;
    }
    if healthy {
        return false;
    }
    consecutive_unresponsive >= 3
}

#[cfg(windows)]
fn assign_sidecar_to_kill_job(pid: u32) {
    use std::sync::OnceLock;
    use windows::Win32::Foundation::{CloseHandle, HANDLE};
    use windows::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    use windows::Win32::System::Threading::{OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE};

    static SIDECAR_JOB: OnceLock<usize> = OnceLock::new();
    let job_raw = *SIDECAR_JOB.get_or_init(|| unsafe {
        let Ok(job) = CreateJobObjectW(None, None) else {
            return 0;
        };
        let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const _,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        )
        .is_err()
        {
            let _ = CloseHandle(job);
            return 0;
        }
        job.0 as usize
    });

    if job_raw == 0 {
        return;
    }

    unsafe {
        if let Ok(proc_handle) = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, false, pid) {
            let job = HANDLE(job_raw as *mut _);
            if let Err(err) = AssignProcessToJobObject(job, proc_handle) {
                tracing::warn!(
                    "Failed to assign sidecar pid {} to Windows Job Object: {}",
                    pid,
                    err
                );
            }
            let _ = CloseHandle(proc_handle);
        }
    }
}

pub fn read_lock_pid(data_root: &str) -> Option<u32> {
    let path = lock_path(data_root);
    let content = std::fs::read_to_string(path).ok()?;
    let val: serde_json::Value = serde_json::from_str(&content).ok()?;
    val.get("pid")
        .and_then(|v| v.as_u64())
        .and_then(|p| u32::try_from(p).ok())
}

pub struct SidecarManager;

impl SidecarManager {
    /// Start the bundled KRYTH bridge sidecar
    /// and wait for `/health` to respond with the authenticated token.
    pub async fn start(
        app: &AppHandle,
        cwd: &str,
        data_root: &str,
    ) -> Result<(u32, DiscoveryFile), String> {
        // The Python bridge treats --data-root as the exact directory containing
        // bridge.discovery.json and bridge.lock.
        std::fs::create_dir_all(Path::new(data_root))
            .map_err(|e| format!("Failed to create bridge data dir: {}", e))?;

        // Delete any stale discovery/lock files from a previous run BEFORE
        // spawning the sidecar so we never read a partial or stale port/PID.
        cleanup_discovery(data_root);

        // Stop any still-alive stale bridge recorded in discovery/lock.
        if let Ok(stale) = read_discovery(data_root) {
            if stale.pid > 0 && Self::is_process_alive(stale.pid) {
                tracing::info!("Stopping stale KRYTH bridge pid {}", stale.pid);
                let _ = Self::stop(stale.pid).await;
            }
        } else if let Some(lock_pid) = read_lock_pid(data_root) {
            if lock_pid > 0 && Self::is_process_alive(lock_pid) {
                tracing::info!("Stopping stale KRYTH bridge from lock pid {}", lock_pid);
                let _ = Self::stop(lock_pid).await;
            }
        }
        cleanup_discovery(data_root);

        tracing::info!(
            "Starting KRYTH sidecar (cwd={}, data_root={})",
            cwd,
            data_root
        );

        // The desktop shell owns the per-session secret. It never travels on
        // the command line or in a URL: the sidecar reads it from the
        // environment and the renderer learns it from the Rust bridge.
        let service_token = std::env::var("KRYTH_BRIDGE_TOKEN")
            .ok()
            .filter(|token| !token.trim().is_empty())
            .unwrap_or_else(|| uuid::Uuid::new_v4().to_string());

        let resource_dir = app
            .path()
            .resource_dir()
            .map_err(|e| format!("Cannot resolve application resource directory: {e}"))?;

        let mut sidecar_cmd = app
            .shell()
            .sidecar("binaries/kryth-bridge-x86_64-pc-windows-msvc")
            .map_err(|e| format!("Bundled kryth-bridge sidecar is not configured: {e}",))?
            .args(["--gui-launch", "--cwd", cwd, "--data-root", data_root])
            .env("KRYTH_BRIDGE_TOKEN", &service_token)
            .env(
                "KRYTH_RESOURCE_DIR",
                resource_dir.to_string_lossy().as_ref(),
            )
            .current_dir(cwd);

        // Propagate runtime environment variables (UV_PYTHON_INSTALL_DIR, CARGO_HOME,
        // JAVA_HOME, …) and prepend runtime bin directories to PATH so the
        // kryth-bridge sidecar can resolve installed runtimes.
        let installed = runtimes::list_installed(app).unwrap_or_default();
        let mut env_vars: Vec<(String, String)> = Vec::new();
        let mut extra_path: Vec<String> = Vec::new();
        for rt in &installed {
            if let Ok(bins) = runtimes::runtime_bin_paths(app, &rt.id) {
                extra_path.extend(bins);
            }
            if let Ok(envs) = runtimes::runtime_env_vars(app, &rt.id) {
                for e in envs {
                    env_vars.push((e.name, e.value));
                }
            }
        }
        for (name, value) in &env_vars {
            sidecar_cmd = sidecar_cmd.env(name, value);
        }
        if !extra_path.is_empty() {
            let current_path = std::env::var("PATH").unwrap_or_default();
            let separator = if current_path.is_empty() { "" } else { ";" };
            let new_path = format!("{}{}{}", extra_path.join(";"), separator, current_path);
            sidecar_cmd = sidecar_cmd.env("PATH", new_path);
        }

        let spawn_started = Instant::now();
        let (mut rx, child) = sidecar_cmd
            .spawn()
            .map_err(|e| format!("Bundled kryth-bridge sidecar failed to start: {}", e))?;
        let pid = child.pid();
        #[cfg(windows)]
        assign_sidecar_to_kill_job(pid);
        tracing::info!("Spawned KRYTH sidecar pid={}", pid);

        // Collect stderr lines so we can surface Python tracebacks on failure.
        let stderr_lines = Arc::new(Mutex::new(Vec::<String>::new()));
        let stderr_lines_clone = Arc::clone(&stderr_lines);

        tokio::spawn(async move {
            use tauri_plugin_shell::process::CommandEvent;
            while let Some(event) = rx.recv().await {
                match event {
                    CommandEvent::Stdout(line) => {
                        let text = String::from_utf8_lossy(&line);
                        if let Some(port) = parse_listening_port(&text) {
                            tracing::info!("[sidecar ready] assigned port={}", port);
                        }
                    }
                    CommandEvent::Stderr(line) => {
                        let text = String::from_utf8_lossy(&line);
                        tracing::warn!("[sidecar stderr] {}", text.trim_end());
                        if let Ok(mut lines) = stderr_lines_clone.lock() {
                            lines.push(text.trim_end().to_string());
                        }
                    }
                    CommandEvent::Error(err) => {
                        tracing::error!("[sidecar error] {}", err);
                    }
                    CommandEvent::Terminated(payload) => {
                        tracing::info!(
                            "[sidecar terminated] code={:?} signal={:?}",
                            payload.code,
                            payload.signal
                        );
                        break;
                    }
                    _ => {}
                }
            }
        });

        match Self::wait_for_health(data_root, Some(pid), Arc::clone(&stderr_lines)).await {
            Ok(discovery) => {
                tracing::info!(
                    "KRYTH sidecar ready pid={} port={} startup_ms={}",
                    pid,
                    discovery.port,
                    spawn_started.elapsed().as_millis()
                );
                Ok((pid, discovery))
            }
            Err(error) => {
                let cleanup = Self::stop(pid).await;
                cleanup_discovery(data_root);
                // Append captured stderr to the error message so the frontend
                // can show the exact Python traceback instead of a generic timeout.
                let stderr_tail = if let Ok(lines) = stderr_lines.lock() {
                    if lines.is_empty() {
                        String::new()
                    } else {
                        format!("\n--- sidecar stderr ---\n{}", lines.join("\n"))
                    }
                } else {
                    String::new()
                };
                match cleanup {
                    Ok(()) => Err(format!("{}{}", error, stderr_tail)),
                    Err(cleanup_error) => Err(format!(
                        "{}; failed to clean up sidecar pid {}: {}",
                        error, pid, cleanup_error
                    )),
                }
            }
        }
    }

    pub async fn check_health(disc: &DiscoveryFile) -> Result<bool, String> {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        use tokio::net::TcpStream;

        let addr = format!("127.0.0.1:{}", disc.port);
        let Ok(Ok(mut stream)) =
            tokio::time::timeout(Duration::from_secs(2), TcpStream::connect(&addr)).await
        else {
            return Ok(false);
        };
        let req = format!(
            "GET /health HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nx-kryth-service-token: {}\r\nConnection: close\r\n\r\n",
            disc.port, disc.token
        );
        let response = tokio::time::timeout(Duration::from_secs(3), async {
            stream.write_all(req.as_bytes()).await?;
            let mut response = Vec::with_capacity(1024);
            stream.take(4096).read_to_end(&mut response).await?;
            Ok::<_, std::io::Error>(response)
        })
        .await;

        if let Ok(Ok(response)) = response {
            match evaluate_health_response(&response, disc) {
                HealthCheckOutcome::Ready => return Ok(true),
                HealthCheckOutcome::Failed => {
                    return Err("KRYTH bridge reported startup failure".to_string());
                }
                HealthCheckOutcome::Pending => {}
            }
        }
        Ok(false)
    }

    /// Wait for the Python bridge `/health` endpoint to report `ready`.
    ///
    /// The bridge's `Agent.__aenter__()` can take well over 15 seconds on cold
    /// start (model loading, MCP handshakes, plugin discovery), so we allow up
    /// to 60 seconds by default. On each poll we also verify the sidecar
    /// process is still alive; if it dies we surface a distinct error instead of
    /// a generic timeout.
    ///
    /// PID handling: on Windows, Python launched via `py.exe`/`uv` can spawn a
    /// child whose PID differs from `Command::spawn().id()`. We therefore
    /// validate `is_process_alive(disc.pid)` (the PID the Python bridge itself
    /// reports in the discovery file) rather than requiring `disc.pid ==
    /// expected_pid`. The spawned `expected_pid` is still tracked for Job
    /// Object cleanup.
    pub async fn wait_for_health(
        data_root: &str,
        expected_pid: Option<u32>,
        stderr_lines: Arc<Mutex<Vec<String>>>,
    ) -> Result<DiscoveryFile, String> {
        let max_attempts: u32 = 600; // 600 * 100ms = 60s
        let wait_started = Instant::now();
        let mut last_status: Option<String> = None;
        for attempt in 0..max_attempts {
            // Fast failure: if either the discovered PID or the spawned PID is
            // no longer alive, abort immediately instead of waiting out the
            // full 60s timeout. Capture stderr so the frontend can show the
            // exact Python traceback.
            if let Some(disc_pid) = read_discovery(data_root)
                .ok()
                .and_then(|d| Some(d.pid))
                .filter(|p| *p > 0)
            {
                if !Self::is_process_alive(disc_pid) {
                    let stderr_tail = stderr_lines
                        .lock()
                        .ok()
                        .map(|lines| {
                            if lines.is_empty() {
                                String::new()
                            } else {
                                format!("\n--- sidecar stderr ---\n{}", lines.join("\n"))
                            }
                        })
                        .unwrap_or_default();
                    return Err(format!(
                        "KRYTH bridge (discovery pid {disc_pid}) exited before becoming ready after {attempt} attempts{stderr_tail}"
                    ));
                }
            }
            if let Some(spawned_pid) = expected_pid {
                if !Self::is_process_alive(spawned_pid) {
                    let stderr_tail = stderr_lines
                        .lock()
                        .ok()
                        .map(|lines| {
                            if lines.is_empty() {
                                String::new()
                            } else {
                                format!("\n--- sidecar stderr ---\n{}", lines.join("\n"))
                            }
                        })
                        .unwrap_or_default();
                    return Err(format!(
                        "KRYTH bridge (spawned pid {spawned_pid}) exited before becoming ready after {attempt} attempts{stderr_tail}"
                    ));
                }
            }
            match read_discovery(data_root) {
                Ok(disc) => {
                    // Validate the discovery file's own PID is alive (handles
                    // launcher/child-PID divergence on Windows). Do not require
                    // disc.pid == expected_pid because py.exe/uv may spawn a
                    // child process with a different PID.
                    if !Self::is_process_alive(disc.pid) {
                        continue;
                    }
                    match Self::check_health(&disc).await {
                        Ok(true) => {
                            tracing::info!(
                                "KRYTH bridge /health ready on attempt {attempt} after {}ms (pid {}, port {})",
                                wait_started.elapsed().as_millis(),
                                disc.pid,
                                disc.port
                            );
                            return Ok(disc);
                        }
                        Ok(false) => {
                            let status = disc.status.clone();
                            if status.as_deref() != last_status.as_deref() {
                                tracing::warn!(
                                    "KRYTH bridge /health not ready yet (attempt {attempt}/{max_attempts}, status={:?}, pid {}, port {})",
                                    status, disc.pid, disc.port
                                );
                                last_status = status;
                            }
                        }
                        Err(e) => {
                            tracing::warn!(
                                "KRYTH bridge /health check error on attempt {attempt}/{max_attempts}: {e}"
                            );
                        }
                    }
                }
                Err(_) => {
                    if attempt % 10 == 0 {
                        tracing::warn!(
                            "KRYTH bridge discovery file not yet readable (attempt {attempt}/{max_attempts})"
                        );
                    }
                }
            }
            let poll_delay = if attempt < 40 { 25 } else { 75 };
            tokio::time::sleep(Duration::from_millis(poll_delay)).await;
        }

        let stderr_tail = stderr_lines
            .lock()
            .ok()
            .map(|lines| {
                if lines.is_empty() {
                    String::new()
                } else {
                    format!("\n--- sidecar stderr ---\n{}", lines.join("\n"))
                }
            })
            .unwrap_or_default();

        Err(format!(
            "Timed out waiting for KRYTH bridge /health after {}s ({max_attempts} attempts){stderr_tail}",
            max_attempts * 100 / 1000
        ))
    }

    #[cfg(windows)]
    pub fn is_process_alive(pid: u32) -> bool {
        use windows::Win32::Foundation::CloseHandle;
        use windows::Win32::System::Threading::{
            GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
        };
        if pid == 0 {
            return false;
        }
        // Direct Win32 query: no subprocess spawn per health poll.
        unsafe {
            match OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) {
                Ok(handle) => {
                    let mut code: u32 = 0;
                    let ok = GetExitCodeProcess(handle, &mut code).is_ok();
                    let _ = CloseHandle(handle);
                    ok && code == 259 // STILL_ACTIVE
                }
                Err(_) => false,
            }
        }
    }

    #[cfg(not(windows))]
    pub fn is_process_alive(pid: u32) -> bool {
        if pid == 0 {
            return false;
        }
        std::path::Path::new(&format!("/proc/{}", pid)).exists()
    }

    pub async fn stop(pid: u32) -> Result<(), String> {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            let mut cmd = std::process::Command::new("taskkill");
            cmd.args(["/PID", &pid.to_string(), "/T", "/F"])
                .creation_flags(0x08000000);
            let output = cmd
                .output()
                .map_err(|e| format!("Failed to run taskkill for pid {}: {}", pid, e))?;
            if !output.status.success() && Self::is_process_alive(pid) {
                return Err(format!(
                    "taskkill failed for pid {}: {}",
                    pid,
                    String::from_utf8_lossy(&output.stderr).trim()
                ));
            }
        }
        #[cfg(not(windows))]
        {
            let _ = std::process::Command::new("kill")
                .args(["-TERM", &pid.to_string()])
                .output();
            tokio::time::sleep(Duration::from_millis(500)).await;
            if Self::is_process_alive(pid) {
                let _ = std::process::Command::new("kill")
                    .args(["-KILL", &pid.to_string()])
                    .output();
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_discovery_path_layout() {
        let p = discovery_path("C:\\temp\\kryth");
        assert!(p.ends_with("bridge.discovery.json"));
        assert_eq!(p, PathBuf::from("C:\\temp\\kryth\\bridge.discovery.json"));
    }

    #[test]
    fn test_discovery_uses_python_bridge_field_names() {
        let json = r#"{
            "host":"127.0.0.1",
            "port":54321,
            "baseUrl":"http://127.0.0.1:54321",
            "pid":12345,
            "startedAt":"2026-11-26T00:00:00Z",
            "serviceEpoch":"epoch-1",
            "serviceToken":"test-token",
            "status":"ready",
            "protocol":"1.0"
        }"#;
        let discovery: DiscoveryFile = serde_json::from_str(json).unwrap();

        assert_eq!(discovery.port, 54321);
        assert_eq!(discovery.token, "test-token");
        assert_eq!(discovery.service_epoch, "epoch-1");
        assert_eq!(discovery.started_at, "2026-11-26T00:00:00Z");
    }

    #[test]
    fn renderer_bridge_info_serialization_never_contains_service_token() {
        let discovery = DiscoveryFile {
            port: 54321,
            token: "secret-do-not-serialize".to_string(),
            pid: 12345,
            service_epoch: "epoch-1".to_string(),
            started_at: "2026-11-26T00:00:00Z".to_string(),
            protocol: "1.0".to_string(),
            status: Some("ready".to_string()),
        };
        let bridge_info = BridgeInfo::from(&discovery);
        let serialized = serde_json::to_value(bridge_info).unwrap();
        assert!(serialized.get("token").is_none());
        assert!(serialized.get("serviceToken").is_none());
        assert_eq!(serialized["port"], 54321);
    }

    #[test]
    fn test_read_discovery_missing_returns_err() {
        let res = read_discovery("C:\\nonexistent_kryth_path_12345");
        assert!(res.is_err());
    }

    #[test]
    fn test_health_requires_matching_instance_identity() {
        let discovery = DiscoveryFile {
            port: 54321,
            token: "test-token".to_string(),
            pid: 12345,
            service_epoch: "epoch-1".to_string(),
            started_at: "2026-11-26T00:00:00Z".to_string(),
            protocol: "1.0".to_string(),
            status: Some("ready".to_string()),
        };
        let response = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"ready\",\"pid\":12345,\"service_epoch\":\"epoch-1\",\"protocol\":\"1.0\"}";
        assert!(health_matches_discovery(response, &discovery));
        let wrong_instance = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"ok\",\"pid\":12346,\"service_epoch\":\"epoch-1\",\"protocol\":\"1.0\"}";
        assert!(!health_matches_discovery(wrong_instance, &discovery));
        let failed_instance = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"failed\",\"pid\":12345,\"service_epoch\":\"epoch-1\",\"protocol\":\"1.0\"}";
        assert!(matches!(
            evaluate_health_response(failed_instance, &discovery),
            HealthCheckOutcome::Failed
        ));
    }

    #[test]
    fn test_cleanup_discovery_removes_file_and_ignores_missing() {
        let dir = std::env::temp_dir().join(format!("kryth-sidecar-test-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let root = dir.to_string_lossy().to_string();
        let disc = discovery_path(&root);
        std::fs::write(&disc, "{}").unwrap();
        assert!(disc.exists());
        cleanup_discovery(&root);
        assert!(!disc.exists());
        cleanup_discovery(&root);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[tokio::test]
    async fn test_wait_for_health_fails_fast_when_pid_exits() {
        let dir = std::env::temp_dir().join(format!("kryth-sidecar-dead-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let root = dir.to_string_lossy().to_string();
        let stderr_lines = std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
        let result = SidecarManager::wait_for_health(&root, Some(999_999_999), stderr_lines).await;
        assert!(result.is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_parse_assigned_port_from_stdout_ready_line() {
        assert_eq!(parse_listening_port(r#"{"port":54321}"#), Some(54321));
        assert_eq!(
            parse_listening_port(r#"{"port":54321,"type":"bridge_listening"}"#),
            Some(54321)
        );
        assert_eq!(parse_listening_port("not json"), None);
        assert_eq!(parse_listening_port(r#"{"port":70000}"#), None);
    }

    #[test]
    fn test_respawn_backoff_and_cap() {
        assert_eq!(respawn_backoff_seconds(1), 2);
        assert_eq!(respawn_backoff_seconds(2), 4);
        assert!(respawn_backoff_seconds(10) <= 30);
        assert!(should_retry_respawn(0, 5));
        assert!(!should_retry_respawn(5, 5));
    }

    #[test]
    fn test_tasklist_pid_match_is_exact() {
        assert!(tasklist_output_has_pid(
            "\"python.exe\",\"12345\",\"Console\",\"1\",\"10,000 K\"",
            12345
        ));
        assert!(!tasklist_output_has_pid(
            "\"python.exe\",\"123456\",\"Console\",\"1\",\"10,000 K\"",
            12345
        ));
    }

    #[test]
    fn test_classify_health_state_distinguishes_states() {
        let discovery = DiscoveryFile {
            port: 54321,
            token: "test-token".to_string(),
            pid: 12345,
            service_epoch: "epoch-1".to_string(),
            started_at: "2026-11-26T00:00:00Z".to_string(),
            protocol: "1.0".to_string(),
            status: Some("ready".to_string()),
        };
        let starting = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"starting\",\"pid\":12345,\"service_epoch\":\"epoch-1\",\"protocol\":\"1.0\"}";
        assert_eq!(
            classify_health_state(starting, &discovery),
            HealthState::Starting
        );
        // starting must not be reported as healthy/ready
        assert!(!health_matches_discovery(starting, &discovery));
        let ready = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"ready\",\"pid\":12345,\"service_epoch\":\"epoch-1\",\"protocol\":\"1.0\"}";
        assert_eq!(
            classify_health_state(ready, &discovery),
            HealthState::Healthy
        );
        let failed = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"failed\",\"pid\":12345,\"service_epoch\":\"epoch-1\",\"protocol\":\"1.0\"}";
        assert_eq!(
            classify_health_state(failed, &discovery),
            HealthState::Failed
        );
    }

    #[test]
    fn test_watchdog_tolerates_transient_unhealthy_while_alive() {
        assert!(!should_trigger_watchdog_respawn(true, true, 0));
        assert!(!should_trigger_watchdog_respawn(true, false, 1));
        assert!(!should_trigger_watchdog_respawn(true, false, 2));
        assert!(should_trigger_watchdog_respawn(true, false, 3));
        assert!(should_trigger_watchdog_respawn(false, false, 0));
    }
}
