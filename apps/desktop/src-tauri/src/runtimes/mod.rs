use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::time::SystemTime;
use tauri::{AppHandle, Manager};

// ─── Data Structures ─────────────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeEntry {
    pub id: String,
    pub name: String,
    pub description: String,
    pub category: String,
    pub version: String,
    pub detect_files: Vec<String>,
    pub detect_commands: Vec<String>,
    pub archive_url: String,
    pub sha256: String,
    pub bin_paths: Vec<String>,
    pub env_vars: Vec<EnvVar>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EnvVar {
    pub name: String,
    pub value: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstalledRuntime {
    pub id: String,
    pub version: String,
    pub installed_at: String,
    pub install_path: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeLock {
    pub version: u32,
    pub installed: Vec<InstalledRuntime>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeInstallResult {
    pub id: String,
    pub name: String,
    pub path: String,
    pub version: String,
    pub sha256: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeDetectionResult {
    pub id: String,
    pub name: String,
    pub reason: String,
    pub severity: String, // "required" | "optional"
}

// ─── Paths ───────────────────────────────────────────────────────────────────

pub fn runtimes_dir(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_local_data_dir()
        .map(|p| p.join("runtimes"))
        .map_err(|e| format!("Cannot resolve application data directory: {e}"))
}

pub fn runtime_install_dir(runtimes_dir: &Path, id: &str, version: &str) -> PathBuf {
    runtimes_dir.join(id).join(version)
}

pub fn lock_path(runtimes_dir: &Path) -> PathBuf {
    runtimes_dir.join("runtimes-lock.json")
}

// ─── Manifest ────────────────────────────────────────────────────────────────

pub fn load_manifest() -> Result<Vec<RuntimeEntry>, String> {
    let json = include_str!("manifest.json");
    let data: serde_json::Value = serde_json::from_str(json)
        .map_err(|e| format!("Failed to parse embedded manifest: {e}"))?;
    let runtimes = data
        .get("runtimes")
        .and_then(|v| v.as_array())
        .ok_or_else(|| "Manifest missing 'runtimes' array".to_string())?;
    let mut result = Vec::new();
    for item in runtimes {
        let entry: RuntimeEntry = serde_json::from_value(item.clone())
            .map_err(|e| format!("Failed to parse runtime entry: {e}"))?;
        result.push(entry);
    }
    result.sort_by(|a, b| a.id.cmp(&b.id));
    Ok(result)
}

pub fn validate_runtime_id(raw: &str) -> Result<(), String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("Runtime id cannot be empty.".to_string());
    }
    if trimmed.len() > 64 {
        return Err("Runtime id is too long.".to_string());
    }
    if !trimmed
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.')
    {
        return Err("Runtime id contains invalid characters.".to_string());
    }
    Ok(())
}

pub fn find_manifest_runtime<'a>(
    manifest: &'a [RuntimeEntry],
    id: &str,
) -> Option<&'a RuntimeEntry> {
    manifest.iter().find(|r| r.id == id)
}

// ─── Lock File ───────────────────────────────────────────────────────────────

pub fn load_lock(runtimes_dir: &Path) -> RuntimeLock {
    let path = lock_path(runtimes_dir);
    match std::fs::read_to_string(&path) {
        Ok(content) => serde_json::from_str(&content).unwrap_or(RuntimeLock {
            version: 1,
            installed: Vec::new(),
        }),
        Err(_) => RuntimeLock {
            version: 1,
            installed: Vec::new(),
        },
    }
}

pub fn save_lock(runtimes_dir: &Path, lock: &RuntimeLock) -> Result<(), String> {
    let path = lock_path(runtimes_dir);
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let json =
        serde_json::to_string_pretty(lock).map_err(|e| format!("Failed to serialize lock: {e}"))?;
    std::fs::write(&path, json).map_err(|e| format!("Failed to write lock file: {e}"))
}

pub fn is_installed(lock: &RuntimeLock, id: &str) -> bool {
    lock.installed.iter().any(|r| r.id == id)
}

pub fn get_installed<'a>(lock: &'a RuntimeLock, id: &str) -> Option<&'a InstalledRuntime> {
    lock.installed.iter().find(|r| r.id == id)
}

// ─── SHA-256 ─────────────────────────────────────────────────────────────────

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    format!("{:x}", hasher.finalize())
}

pub fn sha256_file(path: &Path) -> Result<String, String> {
    let bytes = std::fs::read(path).map_err(|e| format!("Failed to read file for hashing: {e}"))?;
    Ok(sha256_hex(&bytes))
}

fn is_placeholder_hash(hash: &str) -> bool {
    hash.is_empty() || hash.contains("PLACEHOLDER") || hash.len() != 64
}

// ─── Archive Extraction ─────────────────────────────────────────────────────

fn extract_zip(bytes: &[u8], dest: &Path) -> Result<(), String> {
    let cursor = std::io::Cursor::new(bytes);
    let mut archive =
        zip::ZipArchive::new(cursor).map_err(|e| format!("Failed to open zip archive: {e}"))?;
    for i in 0..archive.len() {
        let mut file = archive
            .by_index(i)
            .map_err(|e| format!("Failed to read zip entry {i}: {e}"))?;
        let out_path = match file.enclosed_name() {
            Some(path) => dest.join(path),
            None => continue,
        };
        if file.is_dir() {
            let _ = std::fs::create_dir_all(&out_path);
        } else {
            if let Some(parent) = out_path.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            let mut out_file = std::fs::File::create(&out_path)
                .map_err(|e| format!("Failed to create file {:?}: {e}", out_path))?;
            std::io::copy(&mut file, &mut out_file)
                .map_err(|e| format!("Failed to write file {:?}: {e}", out_path))?;
        }
    }
    Ok(())
}

fn extract_tar_gz(bytes: &[u8], dest: &Path) -> Result<(), String> {
    let gz = flate2::read::GzDecoder::new(std::io::Cursor::new(bytes));
    let mut archive = tar::Archive::new(gz);
    archive
        .unpack(dest)
        .map_err(|e| format!("Failed to extract tar.gz archive: {e}"))
}

// ─── Install / Remove ───────────────────────────────────────────────────────

pub async fn install_runtime(app: &AppHandle, id: &str) -> Result<RuntimeInstallResult, String> {
    let manifest = load_manifest()?;
    let entry = find_manifest_runtime(&manifest, id)
        .ok_or_else(|| format!("Runtime '{id}' not found in manifest"))?;

    let runtimes_dir = runtimes_dir(app)?;
    let lock = load_lock(&runtimes_dir);

    if is_installed(&lock, id) {
        return Err(format!("Runtime '{id}' is already installed"));
    }

    let install_dir = runtime_install_dir(&runtimes_dir, &entry.id, &entry.version);
    let _ = std::fs::create_dir_all(&install_dir);

    // Download
    let response = reqwest::get(&entry.archive_url)
        .await
        .map_err(|e| format!("Failed to fetch runtime from {}: {e}", entry.archive_url))?;

    if !response.status().is_success() {
        return Err(format!(
            "Failed to fetch runtime from {}: HTTP {}",
            entry.archive_url,
            response.status()
        ));
    }

    let bytes = response
        .bytes()
        .await
        .map_err(|e| format!("Failed to read response body: {e}"))?;

    // Verify SHA-256 (skip if placeholder)
    if !is_placeholder_hash(&entry.sha256) {
        let actual_sha = sha256_hex(&bytes);
        if actual_sha != entry.sha256 {
            let _ = std::fs::remove_dir_all(&install_dir);
            return Err(format!(
                "SHA-256 mismatch for runtime '{id}': expected {}, got {}",
                entry.sha256, actual_sha
            ));
        }
    }

    // Determine archive type and extract
    let url_lower = entry.archive_url.to_lowercase();
    if url_lower.ends_with(".zip") {
        extract_zip(&bytes, &install_dir)?;
    } else if url_lower.ends_with(".tar.gz") || url_lower.ends_with(".tgz") {
        extract_tar_gz(&bytes, &install_dir)?;
    } else if url_lower.ends_with(".tar.xz") || url_lower.ends_with(".txz") {
        return Err(format!(
            "Archive type '.tar.xz' not yet supported for runtime '{id}'"
        ));
    } else {
        // Unknown format - save raw file
        let archive_path = install_dir.join("archive.bin");
        std::fs::write(&archive_path, &bytes)
            .map_err(|e| format!("Failed to save archive: {e}"))?;
    }

    // Health check - install directory must be non-empty
    let entries: Vec<_> = std::fs::read_dir(&install_dir)
        .map_err(|e| format!("Failed to read install directory: {e}"))?
        .filter_map(|e| e.ok())
        .collect();
    if entries.is_empty() {
        let _ = std::fs::remove_dir_all(&install_dir);
        return Err(format!("Runtime '{id}' installed but directory is empty"));
    }

    // Record in lock
    let mut lock = lock;
    let timestamp = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs().to_string())
        .unwrap_or_default();
    lock.installed.push(InstalledRuntime {
        id: entry.id.clone(),
        version: entry.version.clone(),
        installed_at: timestamp,
        install_path: install_dir.to_string_lossy().to_string(),
    });
    save_lock(&runtimes_dir, &lock)?;

    let actual_sha = if is_placeholder_hash(&entry.sha256) {
        sha256_hex(&bytes)
    } else {
        entry.sha256.clone()
    };

    Ok(RuntimeInstallResult {
        id: entry.id.clone(),
        name: entry.name.clone(),
        path: install_dir.to_string_lossy().to_string(),
        version: entry.version.clone(),
        sha256: actual_sha,
    })
}

pub async fn remove_runtime(app: &AppHandle, id: &str) -> Result<(), String> {
    let runtimes_dir = runtimes_dir(app)?;
    let mut lock = load_lock(&runtimes_dir);

    if !is_installed(&lock, id) {
        return Err(format!("Runtime '{id}' is not installed"));
    }

    let entry =
        get_installed(&lock, id).ok_or_else(|| format!("Runtime '{id}' not found in lock file"))?;
    let dir = runtime_install_dir(&runtimes_dir, &entry.id, &entry.version);
    if dir.exists() {
        std::fs::remove_dir_all(&dir)
            .map_err(|e| format!("Failed to remove runtime directory: {e}"))?;
    }

    lock.installed.retain(|r| r.id != id);
    save_lock(&runtimes_dir, &lock)
}

// ─── Health Check ────────────────────────────────────────────────────────────

pub fn health_check_runtime(app: &AppHandle, id: &str) -> Result<bool, String> {
    let runtimes_dir = runtimes_dir(app)?;
    let lock = load_lock(&runtimes_dir);
    let entry =
        get_installed(&lock, id).ok_or_else(|| format!("Runtime '{id}' is not installed"))?;
    let dir = runtime_install_dir(&runtimes_dir, &entry.id, &entry.version);
    Ok(dir.exists() && dir.read_dir().map(|d| d.count() > 0).unwrap_or(false))
}

// ─── Env Vars ────────────────────────────────────────────────────────────────

pub fn runtime_env_vars(app: &AppHandle, id: &str) -> Result<Vec<EnvVar>, String> {
    let manifest = load_manifest()?;
    let entry = find_manifest_runtime(&manifest, id)
        .ok_or_else(|| format!("Runtime '{id}' not found in manifest"))?;
    let runtimes_dir = runtimes_dir(app)?;
    let lock = load_lock(&runtimes_dir);
    let installed =
        get_installed(&lock, id).ok_or_else(|| format!("Runtime '{id}' is not installed"))?;
    let install_dir = runtime_install_dir(&runtimes_dir, &installed.id, &installed.version);

    let mut env_vars = entry.env_vars.clone();
    // Resolve paths relative to install dir
    for var in &mut env_vars {
        if var.value.starts_with("${INSTALL_DIR}") {
            var.value = var
                .value
                .replace("${INSTALL_DIR}", &install_dir.to_string_lossy());
        }
        if var.value.starts_with("${BIN_PATH}") {
            let bin_path = install_dir.join(var.value.replace("${BIN_PATH}", ""));
            var.value = bin_path.to_string_lossy().to_string();
        }
    }
    Ok(env_vars)
}

// ─── Bin Paths ───────────────────────────────────────────────────────────────

pub fn runtime_bin_paths(app: &AppHandle, id: &str) -> Result<Vec<String>, String> {
    let manifest = load_manifest()?;
    let entry = find_manifest_runtime(&manifest, id)
        .ok_or_else(|| format!("Runtime '{id}' not found in manifest"))?;
    let runtimes_dir = runtimes_dir(app)?;
    let lock = load_lock(&runtimes_dir);
    let installed =
        get_installed(&lock, id).ok_or_else(|| format!("Runtime '{id}' is not installed"))?;
    let install_dir = runtime_install_dir(&runtimes_dir, &installed.id, &installed.version);

    let mut paths = Vec::new();
    for bp in &entry.bin_paths {
        let resolved = if bp.starts_with("${INSTALL_DIR}") {
            install_dir.join(bp.replace("${INSTALL_DIR}", ""))
        } else {
            install_dir.join(bp)
        };
        paths.push(resolved.to_string_lossy().to_string());
    }
    Ok(paths)
}

// ─── List ────────────────────────────────────────────────────────────────────

pub fn list_installed(app: &AppHandle) -> Result<Vec<InstalledRuntime>, String> {
    let runtimes_dir = runtimes_dir(app)?;
    Ok(load_lock(&runtimes_dir).installed)
}

pub fn list_manifest() -> Result<Vec<RuntimeEntry>, String> {
    load_manifest()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn runtime_id_validation() {
        assert!(validate_runtime_id("node").is_ok());
        assert!(validate_runtime_id("").is_err());
        assert!(validate_runtime_id("bad id").is_err());
        assert!(validate_runtime_id(&"a".repeat(65)).is_err());
    }
}

// ─── Detection ───────────────────────────────────────────────────────────────

/// Detect which runtimes are needed for a workspace but not yet installed.
pub fn detect_missing_runtimes(
    workspace_root: &Path,
    manifest: &[RuntimeEntry],
    installed: &[InstalledRuntime],
) -> Vec<RuntimeDetectionResult> {
    let installed_ids: std::collections::HashSet<&str> =
        installed.iter().map(|r| r.id.as_str()).collect();
    let mut results = Vec::new();

    for entry in manifest {
        if installed_ids.contains(entry.id.as_str()) {
            continue;
        }

        let mut matched_files = Vec::new();
        for df in &entry.detect_files {
            let path = workspace_root.join(df);
            if path.exists() {
                matched_files.push(df.clone());
            }
        }

        if matched_files.is_empty() {
            continue;
        }

        // Check if any detect_command is available in PATH
        let missing_commands: Vec<_> = entry
            .detect_commands
            .iter()
            .filter(|cmd| !command_available(cmd))
            .map(|s| s.as_str())
            .collect();

        let reason = if missing_commands.len() == entry.detect_commands.len() {
            format!(
                "Workspace needs '{}' but command(s) not found: {}",
                entry.name,
                missing_commands.join(", ")
            )
        } else {
            format!("Workspace references '{}'", entry.name)
        };

        results.push(RuntimeDetectionResult {
            id: entry.id.clone(),
            name: entry.name.clone(),
            reason,
            severity: if missing_commands.is_empty() {
                "optional".to_string()
            } else {
                "required".to_string()
            },
        });
    }

    results
}

fn command_available(cmd: &str) -> bool {
    use std::process::Command;
    #[cfg(windows)]
    let output = {
        use std::os::windows::process::CommandExt;
        let mut c = Command::new("where");
        c.arg(cmd).creation_flags(0x08000000);
        c.output()
    };
    #[cfg(not(windows))]
    let output = Command::new("which").arg(cmd).output();
    match output {
        Ok(o) => o.status.success(),
        Err(_) => false,
    }
}

// ─── Tauri Commands ─────────────────────────────────────────────────────────

async fn run_runtime_blocking<T, F>(label: &'static str, f: F) -> Result<T, String>
where
    T: Send + 'static,
    F: FnOnce() -> Result<T, String> + Send + 'static,
{
    tokio::task::spawn_blocking(f)
        .await
        .map_err(|e| format!("{label} task failed: {e}"))?
}

#[tauri::command]
pub async fn runtimes_list_manifest() -> Result<Vec<RuntimeEntry>, String> {
    run_runtime_blocking("runtimes_list_manifest", list_manifest).await
}

#[tauri::command]
pub async fn runtimes_list_installed(app: AppHandle) -> Result<Vec<InstalledRuntime>, String> {
    run_runtime_blocking("runtimes_list_installed", move || list_installed(&app)).await
}

#[tauri::command]
pub async fn runtimes_install(app: AppHandle, id: String) -> Result<RuntimeInstallResult, String> {
    validate_runtime_id(&id)?;
    install_runtime(&app, &id).await
}

#[tauri::command]
pub async fn runtimes_remove(app: AppHandle, id: String) -> Result<(), String> {
    validate_runtime_id(&id)?;
    remove_runtime(&app, &id).await
}

#[tauri::command]
pub async fn runtimes_health_check(app: AppHandle, id: String) -> Result<bool, String> {
    validate_runtime_id(&id)?;
    run_runtime_blocking("runtimes_health_check", move || {
        health_check_runtime(&app, &id)
    })
    .await
}

#[tauri::command]
pub async fn runtimes_env_vars(app: AppHandle, id: String) -> Result<Vec<EnvVar>, String> {
    validate_runtime_id(&id)?;
    run_runtime_blocking("runtimes_env_vars", move || runtime_env_vars(&app, &id)).await
}

#[tauri::command]
pub async fn runtimes_bin_paths(app: AppHandle, id: String) -> Result<Vec<String>, String> {
    validate_runtime_id(&id)?;
    run_runtime_blocking("runtimes_bin_paths", move || runtime_bin_paths(&app, &id)).await
}

#[tauri::command]
pub async fn runtimes_detect(
    app: AppHandle,
    workspace_root: String,
) -> Result<Vec<RuntimeDetectionResult>, String> {
    run_runtime_blocking("runtimes_detect", move || {
        let manifest = load_manifest()?;
        let runtimes_dir = runtimes_dir(&app)?;
        let lock = load_lock(&runtimes_dir);
        let installed = lock.installed;
        Ok(detect_missing_runtimes(
            Path::new(&workspace_root),
            &manifest,
            &installed,
        ))
    })
    .await
}
