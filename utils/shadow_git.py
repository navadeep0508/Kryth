"""Shadow-Git workspace checkpoints.

This module keeps a separate Git repository (in KRYTH's data directory) whose
work tree is the user's workspace. It never touches the workspace's own ``.git``
history, so user commits/branches remain untouched while KRYTH can snapshot and
restore file state for checkpoints.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from config.loader import get_data_dir

# Build output and caches can contain hundreds of thousands of files. They are
# never useful checkpoint state and must not make a snapshot scan the whole
# disk (or be committed into the shadow repository).
_SHADOW_EXCLUDES = (
    "node_modules/",
    "target/",
    ".venv/",
    "venv/",
    "dist/",
    "build/",
    ".next/",
    ".nuxt/",
    ".cache/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    "__pycache__/",
    ".kryth/",
    ".kryth_worktrees/",
    "shadow_git/",
    "*.pyc",
    "*.pyo",
    "*.log",
    "bridge.discovery.json",
    "bridge.lock",
    ".DS_Store",
)

_SHADOW_LOCKS: dict[str, threading.Lock] = {}
_SHADOW_LOCKS_GUARD = threading.Lock()


def _lock_for(git_dir: Path) -> threading.Lock:
    key = str(git_dir)
    with _SHADOW_LOCKS_GUARD:
        lock = _SHADOW_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _SHADOW_LOCKS[key] = lock
        return lock


class ShadowGitManager:
    def __init__(self, workspace_root: str | Path, data_root: str | Path | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        root = Path(data_root).resolve() if data_root is not None else get_data_dir()
        digest = hashlib.sha256(str(self.workspace_root).encode("utf-8")).hexdigest()[:16]
        self.git_dir = root / "shadow_git" / digest
        self.map_path = self.git_dir / "kryth_checkpoint_map.json"
        self._git_bin = shutil.which("git")

    def available(self) -> bool:
        return self._git_bin is not None

    def _env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["GIT_DIR"] = str(self.git_dir)
        env["GIT_WORK_TREE"] = str(self.workspace_root)
        env["GIT_AUTHOR_NAME"] = "KRYTH"
        env["GIT_AUTHOR_EMAIL"] = "kryth@local"
        env["GIT_COMMITTER_NAME"] = "KRYTH"
        env["GIT_COMMITTER_EMAIL"] = "kryth@local"
        return env

    def _run(self, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        if not self._git_bin:
            raise RuntimeError("git is not available")
        self.git_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self._git_bin, *args],
            cwd=str(self.workspace_root),
            env=self._env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if check and proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
        return proc

    def init(self) -> None:
        if not self.available():
            return
        if (self.git_dir / "HEAD").is_file() and (self.git_dir / "config").is_file():
            self._ensure_excludes()
            return
        self.git_dir.mkdir(parents=True, exist_ok=True)
        self._run("init")
        self._run("config", "user.email", "kryth@local")
        self._run("config", "user.name", "KRYTH")
        self._ensure_excludes()

    def _ensure_excludes(self) -> None:
        exclude_path = self.git_dir / "info" / "exclude"
        try:
            exclude_path.parent.mkdir(parents=True, exist_ok=True)
            existing = exclude_path.read_text(encoding="utf-8") if exclude_path.exists() else ""
            lines = set(existing.splitlines())
            missing = [pattern for pattern in _SHADOW_EXCLUDES if pattern not in lines]
            if missing:
                addition = "".join(f"{pattern}\n" for pattern in missing)
                if existing and not existing.endswith("\n"):
                    addition = "\n" + addition
                with exclude_path.open("a", encoding="utf-8") as handle:
                    handle.write(addition)
        except OSError:
            pass

    def _clear_stale_index_lock(self) -> None:
        lock_path = self.git_dir / "index.lock"
        try:
            if lock_path.exists():
                lock_path.unlink()
        except OSError:
            pass

    def snapshot(self, label: str = "checkpoint") -> str | None:
        """Create a shadow commit capturing the current workspace. Return commit hash."""
        if not self.available():
            return None
        lock = _lock_for(self.git_dir)
        with lock:
            self._last_error = None
            self.init()
            for _attempt in range(3):
                try:
                    self._clear_stale_index_lock()
                    add = self._run("add", "-A")
                    if add.returncode != 0:
                        self._last_error = (add.returncode, add.stderr)
                        time.sleep(0.2)
                        continue
                    proc = self._run("commit", "--allow-empty", "-m", label or "checkpoint")
                    head = self._run("rev-parse", "HEAD")
                    if head.returncode == 0 and head.stdout.strip():
                        return head.stdout.strip()
                    self._last_error = (proc.returncode, proc.stdout, proc.stderr, head.stderr)
                except Exception as e:
                    self._last_error = ("exception", repr(e))
                time.sleep(0.2)
            return None

    def current_head(self) -> str | None:
        """Return the current shadow-git checkpoint commit without creating one."""
        if not self.available():
            return None
        try:
            if not (self.git_dir / "HEAD").exists():
                return None
            proc = self._run("rev-parse", "HEAD")
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:
            pass
        return None

    def restore(self, commit: str) -> bool:
        """Restore tracked files to *commit* without touching user's .git."""
        if not self.available() or not commit:
            return False
        lock = _lock_for(self.git_dir)
        with lock:
            try:
                self.init()
                self._clear_stale_index_lock()
                proc = self._run("checkout", commit, "--", ".")
                if proc.returncode != 0:
                    # Fallback: reset worktree
                    proc = self._run("reset", "--hard", commit)
                return proc.returncode == 0
            except Exception:
                return False

    def preview(self, commit: str) -> str:
        if not self.available() or not commit:
            return ""
        try:
            proc = self._run("diff", "--stat", commit, "HEAD")
            return (proc.stdout or proc.stderr or "").strip()
        except Exception:
            return ""

    def _read_map(self) -> dict[str, str]:
        try:
            if self.map_path.exists():
                return json.loads(self.map_path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    def _write_map(self, data: dict[str, str]) -> None:
        try:
            self.map_path.parent.mkdir(parents=True, exist_ok=True)
            self.map_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def map_checkpoint(self, checkpoint_id: str, commit: str) -> None:
        data = self._read_map()
        data[checkpoint_id] = commit
        self._write_map(data)

    def get_commit(self, checkpoint_id: str) -> str | None:
        return self._read_map().get(checkpoint_id)

    def cleanup(self) -> None:
        # Remove shadow repo entirely (used on shutdown). Best-effort.
        try:
            if self.git_dir.exists():
                shutil.rmtree(self.git_dir, ignore_errors=True)
        except Exception:
            pass

    # Compatibility aliases
    def create_snapshot(self, label: str | None = None) -> str | None:
        return self.snapshot(label or "checkpoint")

    def restore_snapshot(self, commit: str) -> bool:
        return self.restore(commit)

    def get_checkpoint_commit(self, checkpoint_id: str) -> str | None:
        return self.get_commit(checkpoint_id)


def create_shadow_git_manager(workspace_root, data_root=None) -> ShadowGitManager:
    return ShadowGitManager(workspace_root, data_root)


# Functional helpers
def snapshot_workspace(workspace_root, data_root=None, label: str = "checkpoint") -> str | None:
    return ShadowGitManager(workspace_root, data_root).snapshot(label)


def restore_workspace(workspace_root, commit, data_root=None) -> bool:
    return ShadowGitManager(workspace_root, data_root).restore(commit)