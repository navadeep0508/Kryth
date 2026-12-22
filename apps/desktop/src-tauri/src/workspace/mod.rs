use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FileEntry {
    pub name: String,
    pub path: String,
    pub is_dir: bool,
    pub size: Option<u64>,
}

const IGNORED_DIRS: &[&str] = &[
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "target",
    "dist",
    ".pytest_cache",
    ".ruff_cache",
];

/// Returns true when `path` is a filesystem root or an OS-owned system root
/// that must never be accepted as a trusted workspace root (which would let a
/// frontend spoof the workspace and read/write outside the intended project).
pub fn is_system_workspace_root(path: &Path) -> bool {
    let canonical = match path.canonicalize() {
        Ok(p) => p,
        Err(_) => return false,
    };
    // Strip the Windows `\\?\` long-path prefix if canonicalize added it.
    let mut text = canonical.to_string_lossy().replace('/', "\\");
    if let Some(rest) = text.strip_prefix(r"\\?\") {
        text = rest.to_string();
    }
    let text = text.trim_start_matches('\\');
    let parts: Vec<String> = text
        .split('\\')
        .filter(|s| !s.is_empty())
        .map(|s| s.to_string())
        .collect();

    if parts.is_empty() {
        return true;
    }
    let is_drive_root = parts[0].ends_with(':');
    // Components measured from the actual filesystem root: for `C:\Windows`
    // that is just `["Windows"]`; for `/etc` that is `["etc"]`.
    let root_depth = if is_drive_root {
        parts.len() - 1
    } else {
        parts.len()
    };
    // A bare drive root (`C:\`) is a filesystem root, never a workspace.
    if is_drive_root && parts.len() == 1 {
        return true;
    }
    // Only the protected root itself is sensitive; a project beneath it is not.
    if root_depth == 1 {
        let first = parts
            .get(if is_drive_root { 1 } else { 0 })
            .map(|s| s.to_lowercase())
            .unwrap_or_default();
        const PROTECTED_FIRST: &[&str] = &[
            "windows",
            "program files",
            "program files (x86)",
            "programdata",
            "system32",
            "syswow64",
            "users",
            "recovery",
            "boot",
            "perflogs",
            "$recycle.bin",
            "system volume information",
            "etc",
            "usr",
            "var",
            "bin",
            "sbin",
            "lib",
            "root",
            "boot",
            "dev",
            "proc",
            "sys",
            "opt",
        ];
        if PROTECTED_FIRST.contains(&first.as_str()) {
            return true;
        }
    }
    false
}

/// Ensure `target` resolves strictly inside `workspace_root` (canonicalized),
/// and that `workspace_root` itself is not a filesystem/system root that a
/// frontend could spoof to escape the intended project boundary.
pub fn resolve_workspace_path(workspace_root: &str, target: &str) -> Result<PathBuf, String> {
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {}", e))?;
    if is_system_workspace_root(&root) {
        return Err("Access denied: workspace root is a system path".to_string());
    }
    let candidate = Path::new(target);
    let joined = if candidate.is_absolute() {
        candidate.to_path_buf()
    } else {
        root.join(candidate)
    };

    // For existing paths, canonicalize directly; for new files, canonicalize parent.
    let resolved = if joined.exists() {
        std::fs::canonicalize(&joined).map_err(|e| e.to_string())?
    } else {
        let parent = joined
            .parent()
            .ok_or_else(|| "Invalid path: no parent".to_string())?;
        let canon_parent = std::fs::canonicalize(parent).map_err(|e| e.to_string())?;
        let file_name = joined
            .file_name()
            .ok_or_else(|| "Invalid path: no file name".to_string())?;
        canon_parent.join(file_name)
    };

    if !resolved.starts_with(&root) {
        return Err("Access denied: path is outside workspace root".to_string());
    }
    Ok(resolved)
}

pub fn list_directory(
    workspace_root: &str,
    dir_path: Option<&str>,
) -> Result<Vec<FileEntry>, String> {
    let target = dir_path.unwrap_or(workspace_root);
    let resolved = resolve_workspace_path(workspace_root, target)?;

    let entries =
        std::fs::read_dir(&resolved).map_err(|e| format!("Failed to read directory: {}", e))?;

    let mut result = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().to_string();
        let meta = entry.metadata().ok();
        let is_dir = meta.as_ref().map(|m| m.is_dir()).unwrap_or(false);
        if is_dir && IGNORED_DIRS.contains(&name.as_str()) {
            continue;
        }
        let size = if is_dir {
            None
        } else {
            meta.as_ref().map(|m| m.len())
        };
        result.push(FileEntry {
            name,
            path: entry.path().to_string_lossy().to_string(),
            is_dir,
            size,
        });
    }

    result.sort_by(|a, b| match (a.is_dir, b.is_dir) {
        (true, false) => std::cmp::Ordering::Less,
        (false, true) => std::cmp::Ordering::Greater,
        _ => a.name.to_lowercase().cmp(&b.name.to_lowercase()),
    });

    Ok(result)
}

pub fn read_workspace_file(workspace_root: &str, file_path: &str) -> Result<String, String> {
    let resolved = resolve_workspace_path(workspace_root, file_path)?;
    let meta = std::fs::metadata(&resolved).map_err(|e| e.to_string())?;
    if meta.len() > 5 * 1024 * 1024 {
        return Err("File exceeds 5 MB editor limit".to_string());
    }
    std::fs::read_to_string(&resolved).map_err(|e| format!("Failed to read file: {}", e))
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct SourceVerification {
    pub status: String,
    pub line_text: String,
    pub reason: String,
    /// 1-based line located in the real file, when one was found.
    pub line: Option<u32>,
    /// 1-based column of the located token in the real file.
    pub column: Option<u32>,
}

/// Find the first selector occurrence at a real rule boundary in the file.
/// Returns 1-based line and column. This never guesses: a selector inside a
/// comment or a declaration value is not a rule start.
fn css_selector_position(content: &str, selector: &str) -> Option<(u32, u32)> {
    let needle = selector.trim();
    if needle.is_empty() {
        return None;
    }
    let mut search_from = 0;
    while let Some(offset) = content[search_from..].find(needle) {
        let index = search_from + offset;
        let before = content[..index].chars().next_back();
        let after = content[index + needle.len()..].chars().next();
        let ok_before = match before {
            None => true,
            Some(c) => c.is_whitespace() || c == '}' || c == '{' || c == ';' || c == ',',
        };
        let ok_after = match after {
            None => true,
            Some(c) => c.is_whitespace() || c == '{' || c == ',',
        };
        if ok_before && ok_after {
            let prefix = &content[..index];
            let line = prefix.matches('\n').count() as u32 + 1;
            let line_start = prefix.rfind('\n').map(|i| i + 1).unwrap_or(0);
            let column = prefix[line_start..].chars().count() as u32 + 1;
            return Some((line, column));
        }
        search_from = index + needle.len();
    }
    None
}

/// Locate a comma-separated selector list that the minifier or formatter may
/// split across lines. Every part must appear in order, separated only by
/// whitespace and commas. The position is the start of the first selector.
fn css_selector_list_position(content: &str, selector: &str) -> Option<(u32, u32)> {
    let parts: Vec<&str> = selector
        .split(',')
        .map(|part| part.trim())
        .filter(|part| !part.is_empty())
        .collect();
    if parts.len() < 2 {
        return None;
    }
    let first = parts[0];
    let mut search_from = 0;
    while let Some(offset) = content[search_from..].find(first) {
        let start = search_from + offset;
        let before = content[..start].chars().next_back();
        let ok_before = match before {
            None => true,
            Some(c) => c.is_whitespace() || c == '}' || c == '{' || c == ';' || c == ',',
        };
        if ok_before {
            let mut cursor = start + first.len();
            let mut matched_all = true;
            for part in &parts[1..] {
                let rest = content[cursor..].trim_start();
                let rest = match rest.strip_prefix(',') {
                    Some(value) => value.trim_start(),
                    None => {
                        matched_all = false;
                        break;
                    }
                };
                if !rest.starts_with(part) {
                    matched_all = false;
                    break;
                }
                cursor = content.len() - rest.len() + part.len();
            }
            let after = content[cursor..].trim_start().chars().next();
            if matched_all && matches!(after, None | Some('{') | Some(',')) {
                let prefix = &content[..start];
                let line = prefix.matches('\n').count() as u32 + 1;
                let line_start = prefix.rfind('\n').map(|i| i + 1).unwrap_or(0);
                let column = prefix[line_start..].chars().count() as u32 + 1;
                return Some((line, column));
            }
        }
        search_from = start + first.len();
    }
    None
}

/// Locate a selector inside one known line, returning its 1-based column.
/// Turn a reported source path into a path that `resolve_workspace_path`
/// accepts. A Windows extended-length path (`\\?\C:\...`) stays absolute;
/// a leading `/` or `\` is removed so a workspace-relative path resolves.
fn workspace_path_candidate(file: &str) -> &str {
    let trimmed = file.trim();
    for prefix in [r"\\?\", "//?/"] {
        if let Some(rest) = trimmed.strip_prefix(prefix) {
            let bytes = rest.as_bytes();
            if bytes.len() >= 2 && bytes[1] == b':' {
                return rest;
            }
            return trimmed;
        }
    }
    trimmed.trim_start_matches(['/', '\\'])
}

fn strip_bom(content: &str) -> &str {
    content.strip_prefix('\u{feff}').unwrap_or(content)
}

fn css_selector_column_in_line(line: &str, selector: &str) -> Option<u32> {
    line.find(selector.trim())
        .map(|byte| line[..byte].chars().count() as u32 + 1)
}

/// Phase 4.0.4: check a page-reported source location against the real file.
///
/// This never edits anything. It resolves the path inside the workspace, reads
/// the file, and checks that the selected tag opens on or near the reported
/// line. A path that escapes the workspace, a missing file, or an out-of-range
/// line returns `unavailable`. A line that does not contain the tag returns
/// `ambiguous`, never a guessed location.
/// Phase 4.0.5: verify a recovered CSS source location against the real file.
/// Checks that the file contains the reported selector and (when provided) the
/// reported property. Never invents a line. Returns `verified` only when both
/// are found; `ambiguous` when the selector is found but the property is not;
/// `unavailable` when the file or selector cannot be resolved.
pub fn verify_css_location(
    workspace_root: &str,
    file: &str,
    line: Option<u32>,
    selector: &str,
    property: Option<&str>,
) -> SourceVerification {
    let unavailable = |reason: String| SourceVerification {
        status: "unavailable".to_string(),
        line_text: String::new(),
        reason,
        line: None,
        column: None,
    };
    if file.trim().is_empty() {
        return unavailable("No CSS source file was reported.".to_string());
    }
    if selector.trim().is_empty() {
        return unavailable("No CSS selector to verify.".to_string());
    }
    let relative = workspace_path_candidate(file);
    let resolved = match resolve_workspace_path(workspace_root, relative) {
        Ok(path) => path,
        Err(err) => return unavailable(err),
    };
    if !resolved.is_file() {
        return unavailable(format!("CSS source file not found: {}", resolved.display()));
    }
    let content = match std::fs::read_to_string(&resolved) {
        Ok(text) => text,
        Err(err) => return unavailable(format!("Cannot read CSS source file: {}", err)),
    };
    let content = strip_bom(&content);
    let located = css_selector_position(&content, selector)
        .or_else(|| css_selector_list_position(&content, selector));
    if located.is_none() {
        return unavailable(format!(
            "Selector '{}' not found as a rule in {}.",
            selector.trim(),
            resolved.display()
        ));
    }
    let (located_line, located_column) = located.unwrap();
    if let Some(prop) = property {
        let prop = prop.trim();
        if !prop.is_empty() && !content.contains(prop) {
            let line_text = match line {
                Some(n) if n >= 1 && (n as usize) <= content.lines().count() => content
                    .lines()
                    .nth(n as usize - 1)
                    .unwrap_or("")
                    .trim()
                    .to_string(),
                _ => String::new(),
            };
            return SourceVerification {
                status: "ambiguous".to_string(),
                line_text,
                reason: format!(
                    "Selector '{}' found but property '{}' not found in {}.",
                    selector.trim(),
                    prop,
                    resolved.display()
                ),
                line: Some(located_line),
                column: Some(located_column),
            };
        }
    }
    let line_count = content.lines().count();
    // A caller-supplied line must really contain the selector. When it does
    // not, the location is ambiguous (never verified) even though the selector
    // exists elsewhere in the file.
    let (verified_line, verified_column) = match line {
        Some(n) if n >= 1 && (n as usize) <= line_count => {
            let text = content.lines().nth(n as usize - 1).unwrap_or("");
            match css_selector_column_in_line(text, selector) {
                Some(column) => (n, column),
                None => {
                    return SourceVerification {
                        status: "ambiguous".to_string(),
                        line_text: text.trim().to_string(),
                        reason: format!(
                            "Line {} in {} does not contain selector '{}' (selector starts at line {}).",
                            n,
                            resolved.display(),
                            selector.trim(),
                            located_line
                        ),
                        line: Some(located_line),
                        column: Some(located_column),
                    };
                }
            }
        }
        _ => (located_line, located_column),
    };
    let line_text = content
        .lines()
        .nth(verified_line as usize - 1)
        .unwrap_or("")
        .trim()
        .to_string();
    SourceVerification {
        status: "verified".to_string(),
        line_text,
        reason: format!(
            "Selector '{}' verified at {}:{}:{}.",
            selector.trim(),
            resolved.display(),
            verified_line,
            verified_column
        ),
        line: Some(verified_line),
        column: Some(verified_column),
    }
}

pub fn verify_source_location(
    workspace_root: &str,
    file: &str,
    line: u32,
    tag: &str,
) -> SourceVerification {
    let unavailable = |reason: String| SourceVerification {
        status: "unavailable".to_string(),
        line_text: String::new(),
        reason,
        line: None,
        column: None,
    };

    if file.trim().is_empty() {
        return unavailable("No source file was reported.".to_string());
    }
    let relative = workspace_path_candidate(file);
    let resolved = match resolve_workspace_path(workspace_root, relative) {
        Ok(path) => path,
        Err(err) => return unavailable(err),
    };
    if !resolved.is_file() {
        return unavailable(format!("Source file not found: {}", resolved.display()));
    }
    let content = match std::fs::read_to_string(&resolved) {
        Ok(text) => text,
        Err(err) => return unavailable(format!("Cannot read source file: {}", err)),
    };
    let content = strip_bom(&content);
    let lines: Vec<&str> = content.lines().collect();
    if line == 0 || line as usize > lines.len() {
        return unavailable(format!(
            "Line {} is outside the file ({} lines).",
            line,
            lines.len()
        ));
    }

    let tag = tag.trim().trim_start_matches('<').to_lowercase();
    if tag.is_empty() {
        return unavailable("No element tag to verify.".to_string());
    }

    let index = line as usize - 1;
    let needle = format!("<{}", tag);
    let start = index.saturating_sub(2);
    let end = (index + 2).min(lines.len().saturating_sub(1));
    let hit = (start..=end).find(|i| lines[*i].to_lowercase().contains(&needle));
    let line_text = lines[index].trim().to_string();

    match hit {
        Some(i) => SourceVerification {
            status: "verified".to_string(),
            line_text,
            reason: format!("Opening <{}> found at line {}.", tag, i + 1),
            line: Some(line),
            column: None,
        },
        None => SourceVerification {
            status: "ambiguous".to_string(),
            line_text,
            reason: format!(
                "Line {} does not contain an opening <{}> (checked lines {}–{}).",
                line,
                tag,
                start + 1,
                end + 1
            ),
            line: Some(line),
            column: None,
        },
    }
}

pub fn write_workspace_file(
    workspace_root: &str,
    file_path: &str,
    expected_content: &str,
    content: &str,
) -> Result<(), String> {
    let resolved = resolve_workspace_path(workspace_root, file_path)?;
    let current_content = std::fs::read_to_string(&resolved)
        .map_err(|e| format!("Cannot verify file before save: {}", e))?;
    if current_content != expected_content {
        return Err(
            "Save conflict: file changed on disk since it was opened. Reload or compare before saving."
                .to_string(),
        );
    }
    // Atomic write: write to a temp file in the same directory, then rename.
    let tmp = resolved.with_extension("kryth-tmp");
    std::fs::write(&tmp, content).map_err(|e| format!("Failed to write temp file: {}", e))?;
    std::fs::rename(&tmp, &resolved).map_err(|e| format!("Failed to commit file write: {}", e))
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SearchMatch {
    pub path: String,
    pub line: usize,
    pub text: String,
}

pub fn create_workspace_file(workspace_root: &str, file_path: &str) -> Result<String, String> {
    let resolved = resolve_workspace_path(workspace_root, file_path)?;
    if resolved.exists() {
        return Err("File already exists".to_string());
    }
    if let Some(parent) = resolved.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("Failed to create parent dir: {e}"))?;
    }
    let tmp = resolved.with_extension("kryth-tmp");
    std::fs::write(&tmp, "").map_err(|e| format!("Failed to create file: {e}"))?;
    std::fs::rename(&tmp, &resolved).map_err(|e| format!("Failed to commit file creation: {e}"))?;
    Ok(resolved.to_string_lossy().to_string())
}

pub fn create_workspace_dir(workspace_root: &str, dir_path: &str) -> Result<String, String> {
    let resolved = resolve_workspace_path(workspace_root, dir_path)?;
    if resolved.exists() {
        return Err("Directory already exists".to_string());
    }
    std::fs::create_dir_all(&resolved).map_err(|e| format!("Failed to create directory: {e}"))?;
    Ok(resolved.to_string_lossy().to_string())
}

pub fn rename_workspace_entry(
    workspace_root: &str,
    old_path: &str,
    new_path: &str,
) -> Result<String, String> {
    let src = resolve_workspace_path(workspace_root, old_path)?;
    if !src.exists() {
        return Err("Source path does not exist".to_string());
    }
    let dst = resolve_workspace_path(workspace_root, new_path)?;
    if dst.exists() {
        return Err("Destination path already exists".to_string());
    }
    std::fs::rename(&src, &dst).map_err(|e| format!("Failed to rename: {e}"))?;
    Ok(dst.to_string_lossy().to_string())
}

pub fn delete_workspace_entry(workspace_root: &str, target_path: &str) -> Result<(), String> {
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {e}"))?;
    let resolved = resolve_workspace_path(workspace_root, target_path)?;
    if resolved == root {
        return Err("Cannot delete the workspace root".to_string());
    }
    if resolved.is_dir() {
        std::fs::remove_dir_all(&resolved).map_err(|e| format!("Failed to delete directory: {e}"))
    } else {
        std::fs::remove_file(&resolved).map_err(|e| format!("Failed to delete file: {e}"))
    }
}

pub fn search_workspace(
    workspace_root: &str,
    query: &str,
    max_results: Option<usize>,
) -> Result<Vec<SearchMatch>, String> {
    let trimmed = query.trim();
    if trimmed.is_empty() {
        return Ok(Vec::new());
    }
    if trimmed.len() > 1000 {
        return Err("Search query is too long.".to_string());
    }
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {e}"))?;
    let needle = trimmed.to_lowercase();
    let limit = max_results.unwrap_or(200).min(500);
    let mut matches = Vec::new();
    let mut stack = vec![root.clone()];

    while let Some(dir) = stack.pop() {
        if matches.len() >= limit {
            break;
        }
        let Ok(entries) = std::fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            if matches.len() >= limit {
                break;
            }
            let name = entry.file_name().to_string_lossy().to_string();
            let path = entry.path();
            let Ok(meta) = entry.metadata() else {
                continue;
            };
            if meta.is_dir() {
                if !IGNORED_DIRS.contains(&name.as_str()) {
                    stack.push(path);
                }
                continue;
            }
            if meta.len() > 1024 * 1024 {
                continue;
            }
            let Ok(content) = std::fs::read_to_string(&path) else {
                continue;
            };
            let rel = path
                .strip_prefix(&root)
                .unwrap_or(&path)
                .to_string_lossy()
                .to_string();
            for (idx, line) in content.lines().enumerate() {
                if line.to_lowercase().contains(&needle) {
                    matches.push(SearchMatch {
                        path: rel.clone(),
                        line: idx + 1,
                        text: line.chars().take(200).collect(),
                    });
                    if matches.len() >= limit {
                        break;
                    }
                }
            }
        }
    }
    Ok(matches)
}

#[derive(Debug, Clone, Serialize)]
pub struct TestRunResult {
    pub runner: String,
    pub command: String,
    pub exit_code: i32,
    pub passed: bool,
    pub output: String,
    pub duration_ms: u64,
}

pub fn run_workspace_tests(
    workspace_root: &str,
    filter: Option<&str>,
) -> Result<TestRunResult, String> {
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {e}"))?;
    let trimmed_filter = filter.map(str::trim).filter(|f| !f.is_empty());
    if let Some(f) = trimmed_filter {
        if f.len() > 200 {
            return Err("Test filter is too long.".to_string());
        }
    }

    let has_pytest = root.join("pyproject.toml").exists()
        || root.join("pytest.ini").exists()
        || root.join("tests").is_dir();
    let has_node = root.join("package.json").exists();
    let has_cargo = root.join("Cargo.toml").exists();

    let (program, args, runner): (&str, Vec<String>, &str) = if has_pytest {
        let mut a = vec![
            "-m".to_string(),
            "pytest".to_string(),
            "-q".to_string(),
            "--tb=short".to_string(),
        ];
        if let Some(f) = trimmed_filter {
            a.push("-k".to_string());
            a.push(f.to_string());
        }
        // Prefer `python3` on non-Windows, `python` on Windows; check availability first.
        #[cfg(target_os = "windows")]
        let python_candidates = ["python", "py"];
        #[cfg(not(target_os = "windows"))]
        let python_candidates = ["python3", "python"];

        let mut selected_python: Option<&str> = None;
        for candidate in &python_candidates {
            let mut probe = std::process::Command::new(candidate);
            probe
                .args(["--version"])
                .stdout(std::process::Stdio::null())
                .stderr(std::process::Stdio::null());
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                probe.creation_flags(0x08000000);
            }
            if probe
                .spawn()
                .and_then(|mut child| child.wait())
                .map(|status| status.success())
                .unwrap_or(false)
            {
                selected_python = Some(*candidate);
                break;
            }
        }

        let Some(python) = selected_python else {
            return Err("Python tests detected but no `python`/`python3` executable found on this machine. Install Python to run workspace tests, or run tests from the KRYTH CLI.".to_string());
        };

        (python, a, "pytest")
    } else if has_node {
        let mut a = vec!["test".to_string()];
        if let Some(f) = trimmed_filter {
            a.push("--".to_string());
            a.push(f.to_string());
        }
        #[cfg(target_os = "windows")]
        let npm_prog = "npm.cmd";
        #[cfg(not(target_os = "windows"))]
        let npm_prog = "npm";
        (npm_prog, a, "npm")
    } else if has_cargo {
        let mut a = vec!["test".to_string()];
        if let Some(f) = trimmed_filter {
            a.push(f.to_string());
        }
        ("cargo", a, "cargo")
    } else {
        return Err(
            "No supported test runner (pytest, package.json, or Cargo.toml) found in workspace."
                .to_string(),
        );
    };

    let cmd_str = format!("{} {}", program, args.join(" "));
    let start = std::time::Instant::now();
    let mut cmd = std::process::Command::new(program);
    cmd.args(&args).current_dir(&root);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let out = cmd
        .output()
        .map_err(|e| format!("Failed to execute {cmd_str}: {e}"))?;
    let duration_ms = start.elapsed().as_millis() as u64;

    let stdout = String::from_utf8_lossy(&out.stdout);
    let stderr = String::from_utf8_lossy(&out.stderr);
    let combined = if stderr.trim().is_empty() {
        stdout.to_string()
    } else if stdout.trim().is_empty() {
        stderr.to_string()
    } else {
        format!("{stdout}\n{stderr}")
    };

    Ok(TestRunResult {
        runner: runner.to_string(),
        command: cmd_str,
        exit_code: out.status.code().unwrap_or(-1),
        passed: out.status.success(),
        output: combined,
        duration_ms,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_blocks_path_traversal() {
        let temp = std::env::temp_dir();
        let root = temp.to_string_lossy().to_string();
        let res = resolve_workspace_path(&root, "../../Windows/System32/drivers/etc/hosts");
        assert!(res.is_err());
    }

    #[test]
    fn test_blocks_absolute_outside_root() {
        let root = std::env::temp_dir().join(format!("kryth-ws-root-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        let outside =
            std::env::temp_dir().join(format!("kryth-ws-outside-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&outside).unwrap();
        std::fs::write(outside.join("secret.txt"), "secret").unwrap();
        let target = outside.join("secret.txt");
        let res = resolve_workspace_path(root.to_str().unwrap(), target.to_str().unwrap());
        assert!(res.is_err(), "absolute path outside root must be denied");
        let _ = std::fs::remove_dir_all(&root);
        let _ = std::fs::remove_dir_all(&outside);
    }

    #[test]
    fn test_allows_path_inside_root() {
        let root = std::env::temp_dir().join(format!("kryth-ws-inside-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        std::fs::write(root.join("a.txt"), "hi").unwrap();
        let res = resolve_workspace_path(root.to_str().unwrap(), "a.txt");
        assert!(res.is_ok());
        let _ = std::fs::remove_dir_all(&root);
    }

    #[cfg(unix)]
    #[test]
    fn test_blocks_symlink_escape() {
        let root = std::env::temp_dir().join(format!("kryth-ws-symroot-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        let outside =
            std::env::temp_dir().join(format!("kryth-ws-symout-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&outside).unwrap();
        std::fs::write(outside.join("secret.txt"), "secret").unwrap();
        let link = root.join("escape");
        let _ = std::os::unix::fs::symlink(&outside, &link);
        let res = resolve_workspace_path(root.to_str().unwrap(), "escape/secret.txt");
        assert!(res.is_err(), "symlink escape must be denied");
        let _ = std::fs::remove_dir_all(&root);
        let _ = std::fs::remove_dir_all(&outside);
    }

    #[test]
    fn test_search_query_too_long() {
        let root = std::env::temp_dir();
        let long_q = "a".repeat(1001);
        let res = search_workspace(root.to_str().unwrap(), &long_q, Some(10));
        assert!(res.is_err());
    }

    #[test]
    fn test_run_tests_filter_too_long() {
        let root = std::env::temp_dir();
        let long_f = "a".repeat(201);
        let res = run_workspace_tests(root.to_str().unwrap(), Some(&long_f));
        assert!(res.is_err());
    }

    #[test]
    fn test_list_directory_succeeds_for_temp() {
        let temp = std::env::temp_dir();
        let root = temp.to_string_lossy().to_string();
        let res = list_directory(&root, None);
        assert!(res.is_ok());
    }

    #[test]
    fn test_rejects_system_workspace_root_windows() {
        // A Windows system root must never be a trusted workspace root.
        assert!(is_system_workspace_root(Path::new(r"C:\Windows")));
        assert!(is_system_workspace_root(Path::new(r"C:\Users")));
        assert!(is_system_workspace_root(Path::new(r"C:\Program Files")));
        assert!(is_system_workspace_root(Path::new(r"C:\")));
        // A genuine project directory is not a system root.
        let project = std::env::temp_dir().join(format!("kryth-proj-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&project).unwrap();
        assert!(!is_system_workspace_root(&project));
        let _ = std::fs::remove_dir_all(&project);
    }

    #[test]
    fn test_resolve_workspace_path_rejects_forged_system_root() {
        // A frontend-supplied workspace root pointing at a system root must be denied.
        let res = resolve_workspace_path(r"C:\Windows", "system32/drivers/etc/hosts");
        assert!(res.is_err(), "system root as workspace root must be denied");
        let res = resolve_workspace_path(r"C:\", "Windows");
        assert!(
            res.is_err(),
            "filesystem root as workspace root must be denied"
        );
    }

    #[test]
    fn test_write_rejects_external_modification() {
        let root = std::env::temp_dir().join(format!("kryth-workspace-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        let file_path = root.join("sample.txt");
        std::fs::write(&file_path, "external edit").unwrap();

        let result = write_workspace_file(
            root.to_str().unwrap(),
            "sample.txt",
            "content loaded earlier",
            "agent edit",
        );

        assert!(result.unwrap_err().contains("Save conflict"));
        assert_eq!(
            std::fs::read_to_string(&file_path).unwrap(),
            "external edit"
        );
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn test_write_succeeds_when_file_matches_expected_content() {
        let root = std::env::temp_dir().join(format!("kryth-workspace-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        let file_path = root.join("sample.txt");
        std::fs::write(&file_path, "before").unwrap();

        write_workspace_file(root.to_str().unwrap(), "sample.txt", "before", "after").unwrap();

        assert_eq!(std::fs::read_to_string(&file_path).unwrap(), "after");
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn test_create_rename_search_and_delete_workspace_entries() {
        let root = std::env::temp_dir().join(format!("kryth-ws-ops-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        let root_str = root.to_str().unwrap();

        create_workspace_dir(root_str, "src").unwrap();
        let created = create_workspace_file(root_str, "src/hello.txt").unwrap();
        std::fs::write(&created, "hello kryth world\nsecond line").unwrap();

        let hits = search_workspace(root_str, "kryth", Some(10)).unwrap();
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].line, 1);

        let renamed = rename_workspace_entry(root_str, "src/hello.txt", "src/renamed.txt").unwrap();
        assert!(std::path::Path::new(&renamed).exists());

        assert!(delete_workspace_entry(root_str, ".").is_err());
        delete_workspace_entry(root_str, "src/renamed.txt").unwrap();
        assert!(!std::path::Path::new(&renamed).exists());
        std::fs::remove_dir_all(root).unwrap();
    }
}

#[cfg(test)]
mod source_verification_tests {
    use super::{verify_css_location, verify_source_location};

    fn fixture() -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "kryth-srcmap-test-{}-{:?}",
            std::process::id(),
            std::thread::current().id()
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("src")).unwrap();
        std::fs::write(
            dir.join("src/App.tsx"),
            "export function App() {\n  return (\n    <h1 id=\"title\">Hi</h1>\n  );\n}\n",
        )
        .unwrap();
        dir
    }

    #[test]
    fn verifies_and_rejects_source_locations() {
        let dir = fixture();
        let root = dir.to_str().unwrap().to_string();

        let ok = verify_source_location(&root, "src/App.tsx", 3, "h1");
        assert_eq!(ok.status, "verified");
        assert!(ok.line_text.contains("<h1"));

        let other_tag = verify_source_location(&root, "src/App.tsx", 2, "section");
        assert_eq!(other_tag.status, "ambiguous");

        let out_of_range = verify_source_location(&root, "src/App.tsx", 99, "h1");
        assert_eq!(out_of_range.status, "unavailable");

        let missing = verify_source_location(&root, "src/Missing.tsx", 1, "h1");
        assert_eq!(missing.status, "unavailable");

        let escaped = verify_source_location(&root, "../outside.tsx", 1, "h1");
        assert_eq!(escaped.status, "unavailable");

        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn verifies_css_locations() {
        let dir = std::env::temp_dir().join(format!("kryth-cssmap-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("src")).unwrap();
        std::fs::write(dir.join("src/theme.css"), ".card {\n  color: red;\n}\n").unwrap();
        let root = dir.to_str().unwrap().to_string();

        let ok = verify_css_location(&root, "src/theme.css", Some(1), ".card", Some("color"));
        assert_eq!(ok.status, "verified");
        assert_eq!(ok.line, Some(1));
        assert_eq!(ok.column, Some(1));

        let located = verify_css_location(&root, "src/theme.css", None, ".card", None);
        assert_eq!(located.status, "verified");
        assert_eq!(located.line, Some(1));
        assert_eq!(located.column, Some(1));

        let wrong_line = verify_css_location(&root, "src/theme.css", Some(3), ".card", None);
        assert_eq!(wrong_line.status, "ambiguous");
        assert_eq!(wrong_line.line, Some(1));
        assert_eq!(wrong_line.column, Some(1));

        std::fs::write(
            dir.join("src/media.css"),
            ".card {\n  color: red;\n}\n\n@media (max-width: 600px) {\n  .card,\n  .other {\n    color: blue;\n  }\n}\n",
        )
        .unwrap();
        let split_list = verify_css_location(&root, "src/media.css", None, ".card, .other", None);
        assert_eq!(split_list.status, "verified");
        assert_eq!(split_list.line, Some(6));
        assert_eq!(split_list.column, Some(3));

        let missing_prop =
            verify_css_location(&root, "src/theme.css", Some(1), ".card", Some("font-size"));
        assert_eq!(missing_prop.status, "ambiguous");

        let missing_sel = verify_css_location(&root, "src/theme.css", Some(1), ".ghost", None);
        assert_eq!(missing_sel.status, "unavailable");

        let escaped = verify_css_location(&root, "../outside.css", Some(1), ".card", None);
        assert_eq!(escaped.status, "unavailable");

        // A Windows extended-length path to a real workspace file resolves.
        // Windows canonicalization already uses this form, so a browser or CDP
        // response may report it.
        let absolute = dir.join("src/theme.css").to_str().unwrap().to_string();
        let extended = format!("\\\\?\\{}", absolute);
        let ext = verify_css_location(&root, &extended, None, ".card", None);
        assert_eq!(ext.status, "verified");
        assert_eq!(ext.line, Some(1));

        // A UTF-8 BOM before the first selector must not block rule matching.
        std::fs::write(
            dir.join("src/bom.css"),
            b"\xEF\xBB\xBF.card {\n  color: green;\n}\n",
        )
        .unwrap();
        let bom = verify_css_location(&root, "src/bom.css", None, ".card", None);
        assert_eq!(bom.status, "verified");
        assert_eq!(bom.line, Some(1));

        // Framework reset selectors split over lines are real rules too.
        std::fs::write(
            dir.join("src/preflight.css"),
            "*,\n::before,\n::after {\n  box-sizing: border-box;\n}\n\nbutton,\ninput,\noptgroup,\nselect,\ntextarea {\n  font: inherit;\n}\n",
        )
        .unwrap();
        let reset = verify_css_location(
            &root,
            "src/preflight.css",
            None,
            "*, ::before, ::after",
            None,
        );
        assert_eq!(reset.status, "verified");
        assert_eq!(reset.line, Some(1));
        let grouped = verify_css_location(
            &root,
            "src/preflight.css",
            None,
            "button, input, optgroup, select, textarea",
            None,
        );
        assert_eq!(grouped.status, "verified");
        assert_eq!(grouped.line, Some(7));
        assert_eq!(grouped.column, Some(1));

        std::fs::remove_dir_all(&dir).unwrap();
    }
}
