"""Git worktree manager for isolated parallel subagents."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any


class WorktreeManager:
    def __init__(self, repo_root: str | Path, base_dir: str | Path | None = None) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.base_dir = Path(base_dir).resolve() if base_dir else (self.repo_root / ".kryth_worktrees")
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(self.repo_root),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def available(self) -> bool:
        return shutil.which("git") is not None

    def create(self, name: str, branch: str | None = None) -> Path | None:
        if not self.available():
            return None
        branch = branch or f"kryth/{name}"
        path = self.base_dir / name
        if path.exists():
            return path
        try:
            self._git("branch", branch)
        except Exception:
            pass
        proc = self._git("worktree", "add", str(path), branch)
        if proc.returncode != 0:
            # Try creating new branch
            proc = self._git("worktree", "add", "-b", branch, str(path))
        if proc.returncode != 0:
            return None
        return path

    def remove(self, name: str) -> bool:
        path = self.base_dir / name
        if not path.exists():
            return True
        proc = self._git("worktree", "remove", "--force", str(path))
        if proc.returncode != 0:
            shutil.rmtree(path, ignore_errors=True)
        return True

    def list(self) -> list[Path]:
        return [p for p in self.base_dir.iterdir() if p.is_dir()] if self.base_dir.exists() else []

    def cleanup_all(self) -> None:
        for child in self.list():
            self.remove(child.name)

    # Aliases
    def create_worktree(self, name: str, branch: str | None = None) -> Path | None:
        return self.create(name, branch)

    def remove_worktree(self, name: str) -> bool:
        return self.remove(name)

    def cleanup(self) -> None:
        self.cleanup_all()


def create_worktree_manager(repo_root, base_dir=None) -> WorktreeManager:
    return WorktreeManager(repo_root, base_dir)


# Functional helpers
def create_worktree(repo_root, name, branch=None, base_dir=None):
    return WorktreeManager(repo_root, base_dir).create(name, branch)


def remove_worktree(repo_root, name, base_dir=None):
    return WorktreeManager(repo_root, base_dir).remove(name)