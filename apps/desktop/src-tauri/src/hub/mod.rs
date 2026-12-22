use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::time::SystemTime;
use tauri::{AppHandle, Manager};

// ─── Data Structures ─────────────────────────────────────────────────────────

/// Normalized unified catalog entry returned to the Extensions Marketplace UI.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CatalogItem {
    pub id: String,
    pub kind: String, // "mcp" | "skill"
    pub name: String,
    pub tagline: String,
    pub description: String,
    pub publisher: String,
    pub verified: bool,
    pub category: String, // "Official" | "Files & DB" | "Web & APIs" | "DevTools"
    pub runtime_or_scope: String,
    pub required_env: Vec<String>,
    pub default_command: Option<String>,
    pub default_args: Vec<String>,
    #[serde(default)]
    pub default_url: Option<String>,
    #[serde(default)]
    pub homepage_url: Option<String>,
    #[serde(default)]
    pub repository_url: Option<String>,
    #[serde(default)]
    pub source: Option<String>,
    pub installed: bool,
    pub connected: bool,
}

const CURATED_CATALOG_JSON: &str = include_str!("curated_catalog.json");

pub fn load_curated_catalog() -> Vec<CatalogItem> {
    serde_json::from_str::<Vec<CatalogItem>>(CURATED_CATALOG_JSON).unwrap_or_default()
}

pub fn normalize_catalog_category(raw: &str, name: &str, desc: &str) -> String {
    let hay = format!("{raw} {name} {desc}").to_lowercase();
    if hay.contains("official") || raw == "Official" {
        return "Official".to_string();
    }
    if hay.contains("file")
        || hay.contains("postgres")
        || hay.contains("sql")
        || hay.contains("supabase")
        || hay.contains("db")
        || hay.contains("sqlite")
    {
        return "Files & DB".to_string();
    }
    if hay.contains("web")
        || hay.contains("fetch")
        || hay.contains("http")
        || hay.contains("browser")
        || hay.contains("react")
        || hay.contains("docs")
        || hay.contains("api")
    {
        return "Web & APIs".to_string();
    }
    "DevTools".to_string()
}

impl CatalogItem {
    pub fn from_metadata(meta: &HubExtensionMetadata) -> Self {
        let runtime_or_scope = if meta.kind == "skill" {
            "workspace".to_string()
        } else if let Some(ref t) = meta.transport {
            t.clone()
        } else if meta.url.is_some() {
            "streamable_http".to_string()
        } else {
            "stdio".to_string()
        };
        let tagline = meta
            .description
            .split('.')
            .next()
            .unwrap_or(&meta.description)
            .trim()
            .chars()
            .take(64)
            .collect::<String>();
        let source = if meta.kind == "skill" {
            meta.repository_url
                .as_deref()
                .and_then(|u| u.strip_prefix("https://github.com/"))
                .map(|s| s.trim_end_matches('/').to_string())
                .or_else(|| meta.source_url.clone())
        } else {
            meta.url.clone().or_else(|| meta.repository_url.clone())
        };
        CatalogItem {
            id: meta.id.clone(),
            kind: meta.kind.clone(),
            name: meta.name.clone(),
            tagline,
            description: meta.description.clone(),
            publisher: meta
                .author
                .clone()
                .unwrap_or_else(|| meta.source_type.clone()),
            verified: meta.source_type == "embedded" || meta.source_type == "curated",
            category: normalize_catalog_category(&meta.category, &meta.name, &meta.description),
            runtime_or_scope,
            required_env: meta.required_env_vars.clone(),
            default_command: meta.command.clone(),
            default_args: meta.args.clone(),
            default_url: meta.url.clone(),
            homepage_url: meta.homepage_url.clone(),
            repository_url: meta.repository_url.clone(),
            source,
            installed: false,
            connected: false,
        }
    }

    pub fn to_metadata(&self) -> HubExtensionMetadata {
        let source_url = self
            .default_url
            .clone()
            .or_else(|| self.repository_url.clone())
            .or_else(|| self.homepage_url.clone());
        HubExtensionMetadata {
            id: self.id.clone(),
            name: self.name.clone(),
            description: self.description.clone(),
            kind: self.kind.clone(),
            category: self.category.clone(),
            author: Some(self.publisher.clone()),
            version: "1.0.0".to_string(),
            source_type: if self.verified {
                "curated".to_string()
            } else {
                "community".to_string()
            },
            source_url,
            homepage_url: self.homepage_url.clone(),
            repository_url: self.repository_url.clone(),
            tags: vec![self.category.clone(), self.runtime_or_scope.clone()],
            required_env_vars: self.required_env.clone(),
            transport: if self.kind == "mcp" {
                Some(self.runtime_or_scope.clone())
            } else {
                None
            },
            command: self.default_command.clone(),
            args: self.default_args.clone(),
            url: self.default_url.clone(),
            installable: true,
            update_available: None,
            latest_version: None,
            last_checked: None,
        }
    }
}

/// Extension metadata returned by registry adapters (embedded or external).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HubExtensionMetadata {
    pub id: String,
    pub name: String,
    pub description: String,
    pub kind: String, // "runtime"
    pub category: String,
    pub author: Option<String>,
    pub version: String,
    pub source_type: String, // "embedded" | "skills_sh" | "github" | "mcp_registry" | "smithery" | "local"
    pub source_url: Option<String>,
    pub homepage_url: Option<String>,
    pub repository_url: Option<String>,
    pub tags: Vec<String>,
    pub required_env_vars: Vec<String>,
    pub transport: Option<String>,
    pub command: Option<String>,
    pub args: Vec<String>,
    pub url: Option<String>,
    pub installable: bool,
    pub update_available: Option<bool>,
    pub latest_version: Option<String>,
    pub last_checked: Option<String>,
}

/// Installation tracking record.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HubInstallation {
    pub id: String,
    pub extension_id: String,
    pub extension_name: String,
    pub extension_kind: String,
    pub source_type: String,
    pub version: String,
    pub status: String, // "discovering" | "validating" | "reviewing" | "installing" | "verifying" | "registered" | "failed" | "cancelled" | "rolled_back"
    pub progress: u8,   // 0-100
    pub error: Option<String>,
    pub created_at: String,
    pub updated_at: String,
    pub approved_at: Option<String>,
    pub completed_at: Option<String>,
}

/// Installation step for lifecycle tracking.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstallationStep {
    pub step: String,
    pub status: String, // "pending" | "in_progress" | "completed" | "failed" | "skipped"
    pub detail: Option<String>,
}

// ─── Paths ───────────────────────────────────────────────────────────────────

/// Returns `<app_data_dir>/hub`
pub fn hub_dir(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_local_data_dir()
        .map(|p| p.join("hub"))
        .map_err(|e| format!("Cannot resolve application data directory: {e}"))
}

/// Returns `<hub_dir>/installations.json`
pub fn installations_path(hub_dir: &Path) -> PathBuf {
    hub_dir.join("installations.json")
}

/// Returns `<hub_dir>/registry_cache.json`
pub fn registry_cache_path(hub_dir: &Path) -> PathBuf {
    hub_dir.join("registry_cache.json")
}

// ─── Installation Lock ───────────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HubInstallationLock {
    #[serde(default = "default_version")]
    pub version: u32,
    #[serde(default)]
    pub installations: Vec<HubInstallation>,
}

fn default_version() -> u32 {
    1
}

pub fn load_installation_lock(hub_dir: &Path) -> HubInstallationLock {
    let path = installations_path(hub_dir);
    match std::fs::read_to_string(&path) {
        Ok(content) => serde_json::from_str(&content).unwrap_or(HubInstallationLock {
            version: 1,
            installations: Vec::new(),
        }),
        Err(_) => HubInstallationLock {
            version: 1,
            installations: Vec::new(),
        },
    }
}

pub fn save_installation_lock(hub_dir: &Path, lock: &HubInstallationLock) -> Result<(), String> {
    let path = installations_path(hub_dir);
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let json = serde_json::to_string_pretty(lock)
        .map_err(|e| format!("Failed to serialize installation lock: {e}"))?;
    std::fs::write(&path, json).map_err(|e| format!("Failed to write installation lock: {e}"))
}

// ─── Registry Cache ──────────────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RegistryCacheEntry {
    pub adapter_type: String,
    pub query: String,
    pub page: u32,
    pub extensions: Vec<HubExtensionMetadata>,
    pub fetched_at: String,
    pub ttl_seconds: u64,
}

pub fn load_registry_cache(hub_dir: &Path) -> HashMap<String, RegistryCacheEntry> {
    let path = registry_cache_path(hub_dir);
    match std::fs::read_to_string(&path) {
        Ok(content) => serde_json::from_str(&content).unwrap_or_default(),
        Err(_) => HashMap::new(),
    }
}

pub fn save_registry_cache(
    hub_dir: &Path,
    cache: &HashMap<String, RegistryCacheEntry>,
) -> Result<(), String> {
    let path = registry_cache_path(hub_dir);
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let json = serde_json::to_string_pretty(cache)
        .map_err(|e| format!("Failed to serialize registry cache: {e}"))?;
    std::fs::write(&path, json).map_err(|e| format!("Failed to write registry cache: {e}"))
}

fn cache_key(adapter_type: &str, query: &str, page: u32) -> String {
    format!("{adapter_type}:{query}:{page}")
}

// ─── Security Validation ─────────────────────────────────────────────────────

/// Validate that a URL uses HTTPS only (no credentials in URL).
pub fn validate_source_url(url: &str) -> Result<(), String> {
    if url.is_empty() {
        return Err("Source URL cannot be empty".to_string());
    }
    if !url.starts_with("https://") {
        return Err("Only https:// source URLs are allowed".to_string());
    }
    if url.contains('@') {
        return Err("Source URL must not contain embedded credentials".to_string());
    }
    if url.contains("://localhost") || url.contains("://127.0.0.1") || url.contains("://0.0.0.0") {
        return Err("Source URL must not reference local addresses".to_string());
    }
    Ok(())
}

/// Validate an extension ID contains only safe characters.
pub fn validate_extension_id(id: &str) -> Result<(), String> {
    if id.is_empty() {
        return Err("Extension ID cannot be empty".to_string());
    }
    if !id
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.')
    {
        return Err("Extension ID must contain only alphanumeric characters, hyphens, underscores, and dots".to_string());
    }
    if id.contains("..") {
        return Err("Extension ID must not contain path traversal sequences".to_string());
    }
    if id.starts_with('.') || id.starts_with('/') || id.starts_with('\\') {
        return Err("Extension ID must not start with '.' or path separators".to_string());
    }
    Ok(())
}

/// Validate a file path is safe (no traversal, no absolute paths outside allowed roots).
pub fn validate_install_path(path: &str) -> Result<(), String> {
    if path.contains("..") {
        return Err("Path must not contain traversal sequences".to_string());
    }
    if Path::new(path).is_absolute() {
        return Err("Path must not be absolute".to_string());
    }
    Ok(())
}

// ─── Registry Adapters ───────────────────────────────────────────────────────

/// Fetch extensions from GitHub (searching for skill and MCP repositories).
#[allow(dead_code)]
async fn fetch_github(
    query: Option<String>,
    page: u32,
    page_size: u32,
) -> Result<Vec<HubExtensionMetadata>, String> {
    let q = query.as_deref().unwrap_or("claude-code skill mcp-server");
    let encoded_q = urlencode(q);
    let url = format!(
        "https://api.github.com/search/repositories?q={encoded_q}&page={page}&per_page={page_size}",
    );

    validate_source_url(&url)?;

    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(10))
        .build()
        .map_err(|e| format!("Failed to create HTTP client: {e}"))?;

    let response = client
        .get(&url)
        .header("Accept", "application/vnd.github+json")
        .header("User-Agent", "KRYTH-Desktop/0.1.0")
        .send()
        .await
        .map_err(|e| format!("Failed to fetch from GitHub: {e}"))?;

    if !response.status().is_success() {
        return Err(format!("GitHub returned HTTP {}", response.status()));
    }

    let data: Value = response
        .json()
        .await
        .map_err(|e| format!("Failed to parse GitHub response: {e}"))?;

    let empty: &Vec<Value> = &Vec::new();
    let items = data
        .get("items")
        .and_then(|v| v.as_array())
        .unwrap_or(empty);

    let mut result = Vec::new();
    for item in items {
        let obj = item.as_object().ok_or("Invalid GitHub entry")?;
        let name = obj
            .get("name")
            .and_then(|v| v.as_str())
            .unwrap_or("Unknown")
            .to_string();
        let description = obj
            .get("description")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let html_url = obj
            .get("html_url")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let kind =
            if description.to_lowercase().contains("mcp") || name.to_lowercase().contains("mcp") {
                "mcp"
            } else {
                "skill"
            };

        result.push(HubExtensionMetadata {
            id: format!(
                "github-{}",
                obj.get("id").and_then(|v| v.as_u64()).unwrap_or(0)
            ),
            name,
            description,
            kind: kind.to_string(),
            category: "developer-tools".to_string(),
            author: obj
                .get("owner")
                .and_then(|o| o.get("login").and_then(|v| v.as_str()))
                .map(|s| s.to_string()),
            version: obj
                .get("default_branch")
                .and_then(|v| v.as_str())
                .unwrap_or("main")
                .to_string(),
            source_type: "github".to_string(),
            source_url: html_url.clone(),
            homepage_url: html_url.clone(),
            repository_url: html_url.clone(),
            tags: vec![],
            required_env_vars: Vec::new(),
            transport: None,
            command: None,
            args: Vec::new(),
            url: html_url.clone(),
            installable: true,
            update_available: None,
            latest_version: None,
            last_checked: None,
        });
    }

    Ok(result)
}

/// Fetch extensions from Smithery (MCP server registry).
#[allow(dead_code)]
async fn fetch_smithery(
    query: Option<String>,
    page: u32,
    page_size: u32,
) -> Result<Vec<HubExtensionMetadata>, String> {
    let q = query.as_deref().unwrap_or("");
    let encoded_q = urlencode(q);
    let url = format!(
        "https://smithery.ai/api/v1/servers?q={encoded_q}&page={page}&page_size={page_size}",
    );

    validate_source_url(&url)?;

    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(10))
        .build()
        .map_err(|e| format!("Failed to create HTTP client: {e}"))?;

    let response = client
        .get(&url)
        .header("Accept", "application/json")
        .send()
        .await
        .map_err(|e| format!("Failed to fetch from Smithery: {e}"))?;

    if !response.status().is_success() {
        return Err(format!("Smithery returned HTTP {}", response.status()));
    }

    let data: Value = response
        .json()
        .await
        .map_err(|e| format!("Failed to parse Smithery response: {e}"))?;

    let empty: &Vec<Value> = &Vec::new();
    let servers = data
        .get("servers")
        .and_then(|v| v.as_array())
        .unwrap_or(empty);

    let mut result = Vec::new();
    for item in servers {
        let obj = item.as_object().ok_or("Invalid Smithery entry")?;
        result.push(HubExtensionMetadata {
            id: obj
                .get("id")
                .and_then(|v| v.as_str())
                .unwrap_or("unknown")
                .to_string(),
            name: obj
                .get("name")
                .and_then(|v| v.as_str())
                .unwrap_or("Unknown Smithery Server")
                .to_string(),
            description: obj
                .get("description")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string(),
            kind: "mcp".to_string(),
            category: obj
                .get("category")
                .and_then(|v| v.as_str())
                .unwrap_or("developer-tools")
                .to_string(),
            author: obj
                .get("author")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            version: obj
                .get("version")
                .and_then(|v| v.as_str())
                .unwrap_or("1.0.0")
                .to_string(),
            source_type: "smithery".to_string(),
            source_url: obj
                .get("url")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            homepage_url: obj
                .get("homepage")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            repository_url: obj
                .get("repository")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            tags: obj
                .get("tags")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .filter_map(|v| v.as_str().map(|s| s.to_string()))
                        .collect()
                })
                .unwrap_or_default(),
            required_env_vars: obj
                .get("required_env_vars")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .filter_map(|v| v.as_str().map(|s| s.to_string()))
                        .collect()
                })
                .unwrap_or_default(),
            transport: obj
                .get("transport")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            command: obj
                .get("command")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            args: obj
                .get("args")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .filter_map(|v| v.as_str().map(|s| s.to_string()))
                        .collect()
                })
                .unwrap_or_default(),
            url: obj
                .get("url")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            installable: obj
                .get("installable")
                .and_then(|v| v.as_bool())
                .unwrap_or(true),
            update_available: obj.get("update_available").and_then(|v| v.as_bool()),
            latest_version: obj
                .get("latest_version")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            last_checked: None,
        });
    }

    Ok(result)
}

/// Simple URL encoding for query parameters.
fn urlencode(s: &str) -> String {
    let mut encoded = String::with_capacity(s.len() * 2);
    for c in s.chars() {
        if c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.' | '~') {
            encoded.push(c);
        } else if c == ' ' {
            encoded.push('+');
        } else {
            for byte in c.encode_utf8(&mut [0u8; 4]).as_bytes() {
                encoded.push('%');
                encoded.push_str(&format!("{byte:02X}"));
            }
        }
    }
    encoded
}

fn filter_curated_items(
    query: Option<&str>,
    kind_filter: Option<&str>,
    category_filter: Option<&str>,
) -> Vec<CatalogItem> {
    let q = query.unwrap_or("").trim().to_lowercase();
    let k = kind_filter.unwrap_or("").trim().to_lowercase();
    let c = category_filter.unwrap_or("").trim().to_lowercase();

    load_curated_catalog()
        .into_iter()
        .filter(|item| {
            if !k.is_empty() && k != "all" && item.kind.to_lowercase() != k {
                return false;
            }
            if !c.is_empty() && c != "all" && item.category.to_lowercase() != c {
                return false;
            }
            if !q.is_empty() {
                let hay = format!(
                    "{} {} {} {} {} {}",
                    item.id,
                    item.name,
                    item.tagline,
                    item.description,
                    item.publisher,
                    item.category
                )
                .to_lowercase();
                if !q.split_whitespace().all(|tok| hay.contains(tok)) {
                    return false;
                }
            }
            true
        })
        .collect()
}

fn curated_fallback_metadata(
    adapter_type: &str,
    query: Option<&str>,
    page_size: u32,
) -> Vec<HubExtensionMetadata> {
    let kind = match adapter_type {
        "smithery" => Some("mcp"),
        "skills_sh" | "skills" => Some("skill"),
        _ => None,
    };
    filter_curated_items(query, kind, None)
        .into_iter()
        .take(page_size as usize)
        .map(|item| item.to_metadata())
        .collect()
}

#[allow(dead_code)]
fn resolve_smithery_or_fallback(
    remote: Result<Vec<HubExtensionMetadata>, String>,
    query: Option<&str>,
    page_size: u32,
) -> Vec<HubExtensionMetadata> {
    match remote {
        Ok(items) if !items.is_empty() => items,
        Ok(_) | Err(_) => curated_fallback_metadata("smithery", query, page_size),
    }
}

#[allow(dead_code)]
async fn fetch_smithery_resilient(
    _query: Option<String>,
    _page: u32,
    page_size: u32,
) -> Vec<HubExtensionMetadata> {
    curated_fallback_metadata("smithery", _query.as_deref(), page_size)
}

/// Dispatch to local offline catalog without firing external marketplace HTTP lookups.
pub async fn fetch_registry_adapter(
    adapter_type: &str,
    query: Option<String>,
    _page: u32,
    page_size: u32,
) -> Result<Vec<HubExtensionMetadata>, String> {
    match adapter_type {
        "curated" | "all" => Ok(curated_fallback_metadata(
            "all",
            query.as_deref(),
            page_size,
        )),
        "smithery" => Ok(curated_fallback_metadata(
            "smithery",
            query.as_deref(),
            page_size,
        )),
        "github" => Ok(curated_fallback_metadata(
            "github",
            query.as_deref(),
            page_size,
        )),
        _ => Err(format!("Unknown registry adapter: {adapter_type}")),
    }
}

// ─── Installation Lifecycle ──────────────────────────────────────────────────

/// Create a new installation record.
pub fn create_installation(
    hub_dir: &Path,
    extension_id: &str,
    extension_name: &str,
    extension_kind: &str,
    source_type: &str,
    version: &str,
) -> Result<HubInstallation, String> {
    validate_extension_id(extension_id)?;

    let mut lock = load_installation_lock(hub_dir);

    // Check for duplicate
    if lock.installations.iter().any(|i| {
        i.extension_id == extension_id && i.status != "cancelled" && i.status != "rolled_back"
    }) {
        return Err(format!(
            "Extension '{extension_id}' already has an active installation"
        ));
    }

    let now = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs().to_string())
        .unwrap_or_default();

    let installation = HubInstallation {
        id: uuid::Uuid::new_v4().to_string(),
        extension_id: extension_id.to_string(),
        extension_name: extension_name.to_string(),
        extension_kind: extension_kind.to_string(),
        source_type: source_type.to_string(),
        version: version.to_string(),
        status: "discovering".to_string(),
        progress: 0,
        error: None,
        created_at: now.clone(),
        updated_at: now.clone(),
        approved_at: None,
        completed_at: None,
    };

    lock.installations.push(installation.clone());
    save_installation_lock(hub_dir, &lock)?;

    Ok(installation)
}

/// Update an installation's status and progress.
pub fn validate_installation_id(raw: &str) -> Result<(), String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("Installation id cannot be empty.".to_string());
    }
    if trimmed.len() > 64 {
        return Err("Installation id is too long.".to_string());
    }
    if !trimmed
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-')
    {
        return Err("Installation id contains invalid characters.".to_string());
    }
    Ok(())
}

pub fn update_installation(
    hub_dir: &Path,
    installation_id: &str,
    status: Option<&str>,
    progress: Option<u8>,
    error: Option<&str>,
) -> Result<HubInstallation, String> {
    validate_installation_id(installation_id)?;
    let mut lock = load_installation_lock(hub_dir);
    let installation = lock
        .installations
        .iter_mut()
        .find(|i| i.id == installation_id)
        .ok_or_else(|| format!("Installation '{installation_id}' not found"))?;

    if let Some(s) = status {
        installation.status = s.to_string();
    }
    if let Some(p) = progress {
        installation.progress = p;
    }
    if let Some(e) = error {
        installation.error = Some(e.to_string());
    }

    let now = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs().to_string())
        .unwrap_or_default();
    installation.updated_at = now.clone();

    if installation.status == "registered"
        || installation.status == "failed"
        || installation.status == "cancelled"
        || installation.status == "rolled_back"
    {
        installation.completed_at = Some(now);
    }

    let result = installation.clone();
    save_installation_lock(hub_dir, &lock)?;
    Ok(result)
}

/// Approve an installation (move from reviewing to installing).
pub fn approve_installation(
    hub_dir: &Path,
    installation_id: &str,
) -> Result<HubInstallation, String> {
    validate_installation_id(installation_id)?;
    let mut lock = load_installation_lock(hub_dir);
    let installation = lock
        .installations
        .iter_mut()
        .find(|i| i.id == installation_id)
        .ok_or_else(|| format!("Installation '{installation_id}' not found"))?;

    if installation.status != "reviewing" {
        return Err(format!(
            "Installation '{installation_id}' is not in reviewing state"
        ));
    }

    installation.status = "installing".to_string();
    installation.progress = 10;
    let now = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs().to_string())
        .unwrap_or_default();
    installation.approved_at = Some(now.clone());
    installation.updated_at = now;

    let result = installation.clone();
    save_installation_lock(hub_dir, &lock)?;
    Ok(result)
}

/// Cancel an in-progress installation.
pub fn cancel_installation(hub_dir: &Path, installation_id: &str) -> Result<(), String> {
    validate_installation_id(installation_id)?;
    let mut lock = load_installation_lock(hub_dir);
    if let Some(installation) = lock
        .installations
        .iter_mut()
        .find(|i| i.id == installation_id)
    {
        if installation.status == "registered"
            || installation.status == "cancelled"
            || installation.status == "rolled_back"
        {
            return Err(format!(
                "Installation '{installation_id}' cannot be cancelled in state {}",
                installation.status
            ));
        }

        installation.status = "cancelled".to_string();
        let now = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .map(|d| d.as_secs().to_string())
            .unwrap_or_default();
        installation.updated_at = now.clone();
        installation.completed_at = Some(now);
    }
    save_installation_lock(hub_dir, &lock)
}

/// Retry a failed installation.
pub fn retry_installation(
    hub_dir: &Path,
    installation_id: &str,
) -> Result<HubInstallation, String> {
    validate_installation_id(installation_id)?;
    let mut lock = load_installation_lock(hub_dir);
    let installation = lock
        .installations
        .iter_mut()
        .find(|i| i.id == installation_id)
        .ok_or_else(|| format!("Installation '{installation_id}' not found"))?;

    if installation.status != "failed" {
        return Err(format!(
            "Installation '{installation_id}' is not in failed state"
        ));
    }

    installation.status = "discovering".to_string();
    installation.progress = 0;
    installation.error = None;
    let now = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs().to_string())
        .unwrap_or_default();
    installation.updated_at = now.clone();
    installation.completed_at = None;

    let result = installation.clone();
    save_installation_lock(hub_dir, &lock)?;
    Ok(result)
}

/// Rollback a failed or partial installation.
pub fn rollback_installation(hub_dir: &Path, installation_id: &str) -> Result<(), String> {
    validate_installation_id(installation_id)?;
    let mut lock = load_installation_lock(hub_dir);
    if let Some(installation) = lock
        .installations
        .iter_mut()
        .find(|i| i.id == installation_id)
    {
        if installation.status == "rolled_back" || installation.status == "cancelled" {
            return Err(format!(
                "Installation '{installation_id}' is already {}",
                installation.status
            ));
        }

        installation.status = "rolled_back".to_string();
        installation.progress = 0;
        let now = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .map(|d| d.as_secs().to_string())
            .unwrap_or_default();
        installation.updated_at = now.clone();
        installation.completed_at = Some(now);
    }
    save_installation_lock(hub_dir, &lock)
}

/// List all installation records.
pub fn list_installations(hub_dir: &Path) -> Result<Vec<HubInstallation>, String> {
    let lock = load_installation_lock(hub_dir);
    Ok(lock.installations)
}

// ─── Tauri Command Wrappers ─────────────────────────────────────────────────

/// Fetch extensions from a registry adapter.
#[tauri::command]
pub async fn hub_fetch_registry(
    app: AppHandle,
    adapter_type: String,
    query: Option<String>,
    page: Option<u32>,
    page_size: Option<u32>,
) -> Result<Vec<HubExtensionMetadata>, String> {
    let dir = hub_dir(&app)?;
    let page = page.unwrap_or(1);
    let page_size = page_size.unwrap_or(20);

    // Check cache first
    let cache = load_registry_cache(&dir);
    let key = cache_key(&adapter_type, query.as_deref().unwrap_or(""), page);
    let now_secs = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);

    if let Some(cached) = cache.get(&key) {
        if now_secs.saturating_sub(cached.fetched_at.parse::<u64>().unwrap_or(0))
            < cached.ttl_seconds
        {
            return Ok(cached.extensions.clone());
        }
    }

    // Fetch from external adapter (never errors cleanly on Smithery/GitHub 404 or timeout; falls back to curated catalog)
    let extensions = fetch_registry_adapter(&adapter_type, query.clone(), page, page_size).await?;

    // Cache the result
    let mut cache = cache;
    cache.insert(
        key,
        RegistryCacheEntry {
            adapter_type: adapter_type.clone(),
            query: query.unwrap_or_default(),
            page,
            extensions: extensions.clone(),
            fetched_at: now_secs.to_string(),
            ttl_seconds: 120,
        },
    );
    let _ = save_registry_cache(&dir, &cache);

    Ok(extensions)
}

/// Local offline-safe catalog query (external marketplace fetches disabled).
#[tauri::command]
pub async fn hub_fetch_catalog(
    _app: AppHandle,
    query: Option<String>,
    kind: Option<String>,
    category: Option<String>,
    _page: Option<u32>,
    page_size: Option<u32>,
) -> Result<Vec<CatalogItem>, String> {
    let q_ref = query.as_deref();
    let kind_ref = kind.as_deref();
    let cat_ref = category.as_deref();
    let limit = page_size.unwrap_or(24) as usize;
    Ok(filter_curated_items(q_ref, kind_ref, cat_ref)
        .into_iter()
        .take(limit)
        .collect())
}

/// Fetch detail for a specific extension from a registry adapter.
#[tauri::command]
pub async fn hub_fetch_registry_detail(
    adapter_type: String,
    id: String,
) -> Result<HubExtensionMetadata, String> {
    validate_extension_id(&id)?;

    // Try each adapter until we find the extension
    let adapters = ["github", "smithery"];
    for adapter in &adapters {
        if adapter_type != *adapter && adapter_type != "all" {
            continue;
        }
        let extensions = fetch_registry_adapter(adapter, None, 1, 100).await?;
        if let Some(ext) = extensions.iter().find(|e| e.id == id) {
            return Ok(ext.clone());
        }
    }

    Err(format!(
        "Extension '{id}' not found in adapter '{adapter_type}'"
    ))
}

async fn run_hub_blocking<T, F>(label: &'static str, f: F) -> Result<T, String>
where
    T: Send + 'static,
    F: FnOnce() -> Result<T, String> + Send + 'static,
{
    tokio::task::spawn_blocking(f)
        .await
        .map_err(|e| format!("{label} task failed: {e}"))?
}

/// Create a new installation record.
#[tauri::command]
pub async fn hub_create_installation(
    app: AppHandle,
    extension_id: String,
    extension_name: String,
    extension_kind: String,
    source_type: String,
    version: String,
) -> Result<HubInstallation, String> {
    run_hub_blocking("hub_create_installation", move || {
        let dir = hub_dir(&app)?;
        create_installation(
            &dir,
            &extension_id,
            &extension_name,
            &extension_kind,
            &source_type,
            &version,
        )
    })
    .await
}

/// Update an installation record.
#[tauri::command]
pub async fn hub_update_installation(
    app: AppHandle,
    installation_id: String,
    status: Option<String>,
    progress: Option<u8>,
    error: Option<String>,
) -> Result<HubInstallation, String> {
    run_hub_blocking("hub_update_installation", move || {
        let dir = hub_dir(&app)?;
        update_installation(
            &dir,
            &installation_id,
            status.as_deref(),
            progress,
            error.as_deref(),
        )
    })
    .await
}

/// Approve an installation.
#[tauri::command]
pub async fn hub_approve_installation(
    app: AppHandle,
    installation_id: String,
) -> Result<HubInstallation, String> {
    run_hub_blocking("hub_approve_installation", move || {
        let dir = hub_dir(&app)?;
        approve_installation(&dir, &installation_id)
    })
    .await
}

/// Cancel an installation.
#[tauri::command]
pub async fn hub_cancel_installation(
    app: AppHandle,
    installation_id: String,
) -> Result<(), String> {
    run_hub_blocking("hub_cancel_installation", move || {
        let dir = hub_dir(&app)?;
        cancel_installation(&dir, &installation_id)
    })
    .await
}

/// Retry a failed installation.
#[tauri::command]
pub async fn hub_retry_installation(
    app: AppHandle,
    installation_id: String,
) -> Result<HubInstallation, String> {
    run_hub_blocking("hub_retry_installation", move || {
        let dir = hub_dir(&app)?;
        retry_installation(&dir, &installation_id)
    })
    .await
}

/// Rollback an installation.
#[tauri::command]
pub async fn hub_rollback_installation(
    app: AppHandle,
    installation_id: String,
) -> Result<(), String> {
    run_hub_blocking("hub_rollback_installation", move || {
        let dir = hub_dir(&app)?;
        rollback_installation(&dir, &installation_id)
    })
    .await
}

/// List all installations.
#[tauri::command]
pub async fn hub_list_installations(app: AppHandle) -> Result<Vec<HubInstallation>, String> {
    run_hub_blocking("hub_list_installations", move || {
        let dir = hub_dir(&app)?;
        list_installations(&dir)
    })
    .await
}

// ─── Tests ─────────────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_validate_source_url_accepts_https() {
        assert!(validate_source_url("https://example.com").is_ok());
        assert!(validate_source_url("https://example.com/path").is_ok());
    }

    #[test]
    fn test_validate_source_url_rejects_http() {
        assert!(validate_source_url("http://example.com").is_err());
    }

    #[test]
    fn test_validate_source_url_rejects_credentials() {
        assert!(validate_source_url("https://user:pass@example.com").is_err());
        assert!(validate_source_url("https://token@example.com").is_err());
    }

    #[test]
    fn test_validate_source_url_rejects_local_addresses() {
        assert!(validate_source_url("https://localhost:3000").is_err());
        assert!(validate_source_url("https://127.0.0.1:3000").is_err());
        assert!(validate_source_url("https://0.0.0.0:3000").is_err());
    }

    #[test]
    fn test_validate_source_url_rejects_empty() {
        assert!(validate_source_url("").is_err());
    }

    #[test]
    fn test_validate_extension_id_accepts_safe() {
        assert!(validate_extension_id("my-skill").is_ok());
        assert!(validate_extension_id("my_skill_v1.0").is_ok());
        assert!(validate_extension_id("skill.name").is_ok());
        assert!(validate_extension_id("abc123").is_ok());
    }

    #[test]
    fn test_validate_extension_id_rejects_traversal() {
        assert!(validate_extension_id("..").is_err());
        assert!(validate_extension_id("../foo").is_err());
        assert!(validate_extension_id("foo/..").is_err());
    }

    #[test]
    fn test_validate_extension_id_rejects_invalid_chars() {
        assert!(validate_extension_id("my skill").is_err());
        assert!(validate_extension_id("my@skill").is_err());
    }

    #[test]
    fn test_validate_extension_id_rejects_empty_and_dotfile() {
        assert!(validate_extension_id("").is_err());
        assert!(validate_extension_id(".hidden").is_err());
    }

    #[test]
    fn test_validate_install_path_rejects_traversal() {
        assert!(validate_install_path("../etc/passwd").is_err());
        assert!(validate_install_path("foo/../../bar").is_err());
    }

    #[test]
    fn test_validate_install_path_rejects_absolute() {
        assert!(validate_install_path("C:\\etc\\passwd").is_err());
        assert!(validate_install_path("\\\\server\\share").is_err());
    }

    #[test]
    fn test_validate_install_path_accepts_relative() {
        assert!(validate_install_path("hub/extensions/foo").is_ok());
        assert!(validate_install_path("foo/bar").is_ok());
    }

    #[test]
    fn test_urlencode_encodes_special_chars() {
        assert_eq!(urlencode("hello world"), "hello+world");
        assert_eq!(urlencode("a&b=c"), "a%26b%3Dc");
        assert_eq!(urlencode("normal"), "normal");
        assert_eq!(urlencode("a-b_c.d~e"), "a-b_c.d~e");
    }

    #[test]
    fn test_cache_key() {
        assert_eq!(cache_key("github", "query", 1), "github:query:1");
        assert_eq!(cache_key("skills_sh", "", 2), "skills_sh::2");
    }

    #[test]
    fn test_validate_extension_id_rejects_path_separators() {
        assert!(validate_extension_id("/absolute").is_err());
        assert!(validate_extension_id("\\windows").is_err());
    }

    #[test]
    fn test_installation_id_validation() {
        assert!(validate_installation_id("550e8400-e29b-41d4-a716-446655440000").is_ok());
        assert!(validate_installation_id("").is_err());
        assert!(validate_installation_id("bad id").is_err());
        assert!(validate_installation_id(&"a".repeat(65)).is_err());
    }

    #[test]
    fn test_curated_catalog_contains_verified_mcp_and_skills() {
        let items = load_curated_catalog();
        assert!(items
            .iter()
            .any(|i| i.id == "filesystem" && i.kind == "mcp" && i.verified));
        assert!(items.iter().any(|i| i.id == "supabase" && i.kind == "mcp"));
        assert!(items.iter().any(|i| i.id == "vercel" && i.kind == "mcp"));
        assert!(items.iter().any(|i| i.kind == "skill"));
    }

    #[test]
    fn test_filter_curated_items_by_kind_and_category() {
        let db_items = filter_curated_items(None, Some("mcp"), Some("Files & DB"));
        assert!(!db_items.is_empty());
        assert!(db_items
            .iter()
            .all(|i| i.kind == "mcp" && i.category == "Files & DB"));

        let github = filter_curated_items(Some("github"), Some("mcp"), None);
        assert!(github.iter().any(|i| i.id == "github"
            && i.required_env
                .contains(&"GITHUB_PERSONAL_ACCESS_TOKEN".to_string())));
    }

    #[test]
    fn test_smithery_404_falls_back_gracefully_to_curated_catalog() {
        let recovered = resolve_smithery_or_fallback(
            Err("Smithery returned HTTP 404 Not Found".to_string()),
            Some("filesystem"),
            20,
        );
        assert!(!recovered.is_empty());
        assert!(recovered.iter().any(|m| m.id == "filesystem"));

        let converted = CatalogItem::from_metadata(&recovered[0]);
        assert_eq!(converted.kind, "mcp");
        assert!(converted.verified);
    }
}
