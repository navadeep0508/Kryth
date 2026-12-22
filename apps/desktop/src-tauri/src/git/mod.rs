use serde::Serialize;
use std::path::{Path, PathBuf};
use std::process::Command;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

use crate::workspace::resolve_workspace_path;

#[derive(Debug, Clone, Serialize)]
pub struct GitFileStatus {
    pub path: String,
    pub index_status: String,
    pub worktree_status: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct GitStatusSummary {
    pub is_repo: bool,
    pub branch: Option<String>,
    pub entries: Vec<GitFileStatus>,
}

fn run_git(workspace_root: &str, args: &[&str]) -> Result<std::process::Output, String> {
    let root = Path::new(workspace_root);
    if !root.is_dir() {
        return Err("Workspace path must be an existing directory".to_string());
    }
    let mut cmd = Command::new("git");
    cmd.args(args).current_dir(root);
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd.output()
        .map_err(|e| format!("Failed to execute git: {e}"))
}

pub fn git_status(workspace_root: &str) -> Result<GitStatusSummary, String> {
    let check = run_git(workspace_root, &["rev-parse", "--is-inside-work-tree"])?;
    if !check.status.success() {
        return Ok(GitStatusSummary {
            is_repo: false,
            branch: None,
            entries: Vec::new(),
        });
    }

    let branch_out = run_git(workspace_root, &["rev-parse", "--abbrev-ref", "HEAD"])?;
    let branch = if branch_out.status.success() {
        Some(
            String::from_utf8_lossy(&branch_out.stdout)
                .trim()
                .to_string(),
        )
    } else {
        None
    };

    let status_out = run_git(workspace_root, &["status", "--porcelain=v1", "-uall"])?;
    if !status_out.status.success() {
        return Err(String::from_utf8_lossy(&status_out.stderr)
            .trim()
            .to_string());
    }

    let mut entries = Vec::new();
    for line in String::from_utf8_lossy(&status_out.stdout).lines() {
        if line.len() < 4 {
            continue;
        }
        let x = line.chars().next().unwrap_or(' ').to_string();
        let y = line.chars().nth(1).unwrap_or(' ').to_string();
        let raw_path = line[3..].trim();
        let path = raw_path
            .rsplit_once(" -> ")
            .map(|(_, new_p)| new_p)
            .unwrap_or(raw_path)
            .trim_matches('"')
            .to_string();
        entries.push(GitFileStatus {
            path,
            index_status: x,
            worktree_status: y,
        });
    }

    Ok(GitStatusSummary {
        is_repo: true,
        branch,
        entries,
    })
}

pub fn git_diff(
    workspace_root: &str,
    file_path: Option<&str>,
    staged: bool,
) -> Result<String, String> {
    let mut args = vec!["diff"];
    if staged {
        args.push("--cached");
    }
    let resolved_rel;
    if let Some(target) = file_path {
        let root = std::fs::canonicalize(workspace_root)
            .map_err(|e| format!("Invalid workspace root: {e}"))?;
        let resolved = resolve_workspace_path(workspace_root, target)?;
        resolved_rel = resolved
            .strip_prefix(&root)
            .unwrap_or(&resolved)
            .to_string_lossy()
            .to_string();
        args.push("--");
        args.push(&resolved_rel);
    }
    let out = run_git(workspace_root, &args)?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(String::from_utf8_lossy(&out.stdout).to_string())
}

pub fn git_stage(workspace_root: &str, paths: Vec<String>) -> Result<(), String> {
    if paths.is_empty() {
        return Ok(());
    }
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {e}"))?;
    let mut rel_paths = Vec::with_capacity(paths.len());
    for p in &paths {
        let resolved = resolve_workspace_path(workspace_root, p)?;
        rel_paths.push(
            resolved
                .strip_prefix(&root)
                .unwrap_or(&resolved)
                .to_string_lossy()
                .to_string(),
        );
    }
    let mut args = vec!["add", "--"];
    for p in &rel_paths {
        args.push(p.as_str());
    }
    let out = run_git(workspace_root, &args)?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(())
}

pub fn git_unstage(workspace_root: &str, paths: Vec<String>) -> Result<(), String> {
    if paths.is_empty() {
        return Ok(());
    }
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {e}"))?;
    let mut rel_paths = Vec::with_capacity(paths.len());
    for p in &paths {
        let resolved = resolve_workspace_path(workspace_root, p)?;
        rel_paths.push(
            resolved
                .strip_prefix(&root)
                .unwrap_or(&resolved)
                .to_string_lossy()
                .to_string(),
        );
    }
    let mut args = vec!["reset", "HEAD", "--"];
    for p in &rel_paths {
        args.push(p.as_str());
    }
    let out = run_git(workspace_root, &args)?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(())
}

pub fn git_commit(workspace_root: &str, message: &str) -> Result<String, String> {
    let trimmed = message.trim();
    if trimmed.is_empty() {
        return Err("Commit message cannot be empty".to_string());
    }
    if trimmed.len() > 100_000 {
        return Err("Commit message is too long.".to_string());
    }
    let out = run_git(workspace_root, &["commit", "-m", trimmed])?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
        let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
        return Err(if err.is_empty() { stdout } else { err });
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

pub fn git_discard(workspace_root: &str, paths: Vec<String>) -> Result<(), String> {
    if paths.is_empty() {
        return Ok(());
    }
    let root = std::fs::canonicalize(workspace_root)
        .map_err(|e| format!("Invalid workspace root: {e}"))?;
    let mut rel_paths = Vec::with_capacity(paths.len());
    for p in &paths {
        let resolved = resolve_workspace_path(workspace_root, p)?;
        rel_paths.push(
            resolved
                .strip_prefix(&root)
                .unwrap_or(&resolved)
                .to_string_lossy()
                .to_string(),
        );
    }
    let mut args = vec!["checkout", "--"];
    for p in &rel_paths {
        args.push(p.as_str());
    }
    let out = run_git(workspace_root, &args)?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(())
}

pub fn worktree_base(workspace_root: &str) -> PathBuf {
    Path::new(workspace_root).join(".kryth_worktrees")
}

pub fn worktree_list(workspace_root: &str) -> Result<Vec<String>, String> {
    let out = run_git(workspace_root, &["worktree", "list", "--porcelain"])?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    let mut result = Vec::new();
    for line in String::from_utf8_lossy(&out.stdout).lines() {
        if let Some(path) = line.strip_prefix("worktree ") {
            result.push(path.to_string());
        }
    }
    Ok(result)
}

pub fn worktree_create(workspace_root: &str, name: &str) -> Result<String, String> {
    if name.trim().is_empty() {
        return Err("Worktree name cannot be empty".to_string());
    }
    let base = worktree_base(workspace_root);
    std::fs::create_dir_all(&base).map_err(|e| format!("Failed to create worktree base: {e}"))?;
    let path = base.join(name);
    let path_str = path.to_string_lossy().to_string();
    let branch = format!("kryth/{}", name);
    let out = run_git(
        workspace_root,
        &["worktree", "add", "-b", &branch, &path_str],
    );
    let out = match out {
        Ok(o) if o.status.success() => o,
        _ => run_git(workspace_root, &["worktree", "add", &path_str, &branch])?,
    };
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(path_str)
}

pub fn worktree_diff(workspace_root: &str, name: &str) -> Result<String, String> {
    let base = worktree_base(workspace_root);
    let path = base.join(name);
    if !path.is_dir() {
        return Err("Worktree does not exist".to_string());
    }
    let path_str = path.to_string_lossy().to_string();
    let out = run_git(&path_str, &["diff"])?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(String::from_utf8_lossy(&out.stdout).to_string())
}

pub fn worktree_merge(workspace_root: &str, name: &str) -> Result<String, String> {
    let branch = format!("kryth/{}", name);
    let out = run_git(
        workspace_root,
        &[
            "merge",
            "--no-ff",
            &branch,
            "-m",
            &format!("Merge worktree {}", name),
        ],
    )?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

pub fn worktree_cherry_pick(workspace_root: &str, commit: &str) -> Result<String, String> {
    let out = run_git(workspace_root, &["cherry-pick", commit])?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

pub fn worktree_remove(workspace_root: &str, name: &str) -> Result<(), String> {
    let base = worktree_base(workspace_root);
    let path = base.join(name);
    let path_str = path.to_string_lossy().to_string();
    let _ = run_git(
        workspace_root,
        &["worktree", "remove", "--force", &path_str],
    );
    if path.exists() {
        let _ = std::fs::remove_dir_all(&path);
    }
    Ok(())
}

pub fn worktree_cleanup_all(workspace_root: &str) -> Result<(), String> {
    let base = worktree_base(workspace_root);
    if base.exists() {
        if let Ok(entries) = std::fs::read_dir(&base) {
            for entry in entries.flatten() {
                if entry.path().is_dir() {
                    let name = entry.file_name().to_string_lossy().to_string();
                    let _ = worktree_remove(workspace_root, &name);
                }
            }
        }
        let _ = std::fs::remove_dir_all(&base);
    }
    let _ = run_git(workspace_root, &["worktree", "prune"]);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[allow(clippy::permissions_set_readonly_false)]
    fn cleanup_temp_repo(dir: &Path) {
        if let Err(err) = std::fs::remove_dir_all(dir) {
            // On Windows, git pack/index files can retain read-only or brief handle locks.
            if err.kind() == std::io::ErrorKind::PermissionDenied {
                let mut stack = vec![dir.to_path_buf()];
                while let Some(cur) = stack.pop() {
                    if let Ok(entries) = std::fs::read_dir(&cur) {
                        for entry in entries.flatten() {
                            let path = entry.path();
                            if let Ok(meta) = entry.metadata() {
                                let mut perms = meta.permissions();
                                if perms.readonly() {
                                    perms.set_readonly(false);
                                    let _ = std::fs::set_permissions(&path, perms);
                                }
                                if meta.is_dir() {
                                    stack.push(path);
                                }
                            }
                        }
                    }
                }
                let _ = std::fs::remove_dir_all(dir);
            }
        }
    }

    #[test]
    fn test_git_commit_message_too_long() {
        let dir = std::env::temp_dir().join(format!("kryth-gittl-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let root = dir.to_str().unwrap();
        assert!(run_git(root, &["init"]).unwrap().status.success());
        let long_msg = "a".repeat(100_001);
        let res = git_commit(root, &long_msg);
        assert!(res.is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_git_status_non_repo() {
        let dir = std::env::temp_dir().join(format!("kryth-nonrepo-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let summary = git_status(dir.to_str().unwrap()).unwrap();
        assert!(!summary.is_repo);
        assert!(summary.entries.is_empty());
        cleanup_temp_repo(&dir);
    }

    #[test]
    fn test_git_status_stage_diff_unstage() {
        let dir = std::env::temp_dir().join(format!("kryth-gitrepo-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let root = dir.to_str().unwrap();
        let init = run_git(root, &["init"]).unwrap();
        assert!(init.status.success());

        std::fs::write(dir.join("hello.txt"), "one\n").unwrap();
        let summary = git_status(root).unwrap();
        assert!(summary.is_repo);
        assert_eq!(summary.entries.len(), 1);
        assert_eq!(summary.entries[0].path, "hello.txt");

        git_stage(root, vec!["hello.txt".to_string()]).unwrap();
        let staged_diff = git_diff(root, Some("hello.txt"), true).unwrap();
        assert!(staged_diff.contains("+one"));

        cleanup_temp_repo(&dir);
    }

    #[test]
    fn test_git_discard_reverts_modified_file() {
        let dir = std::env::temp_dir().join(format!("kryth-gitdiscard-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let root = dir.to_str().unwrap();
        assert!(run_git(root, &["init"]).unwrap().status.success());
        assert!(run_git(root, &["config", "user.email", "test@kryth.local"])
            .unwrap()
            .status
            .success());
        assert!(run_git(root, &["config", "user.name", "KRYTH"])
            .unwrap()
            .status
            .success());

        std::fs::write(dir.join("note.txt"), "original\n").unwrap();
        git_stage(root, vec!["note.txt".to_string()]).unwrap();
        git_commit(root, "initial").unwrap();

        std::fs::write(dir.join("note.txt"), "modified\n").unwrap();
        git_discard(root, vec!["note.txt".to_string()]).unwrap();
        let restored = std::fs::read_to_string(dir.join("note.txt")).unwrap();
        assert_eq!(restored.trim(), "original");

        cleanup_temp_repo(&dir);
    }
}
