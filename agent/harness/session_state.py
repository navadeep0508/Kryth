"""Per-workspace session state used by the harness.

Tracks which files the agent has read (and their content digest, so a stale
edit is refused), which code files it has modified (so turn completion can be
gated on a real compile check), which files it created (so an orphaned module
can be caught), the added lines of each write (so stub markers are only
checked on new code), and the cached project fingerprint.

State is keyed by the workspace root. ``Session`` resets it when a session
starts, so one chat never inherits another chat's read/mutated file list.
"""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

CODE_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".py", ".rs"}

_LOCK = threading.RLock()
_STATES: dict[str, "WorkspaceSessionState"] = {}


def _normalize(path: Path | str) -> str:
    try:
        resolved = Path(path).expanduser().resolve()
    except (OSError, ValueError):
        resolved = Path(path)
    return os.path.normcase(str(resolved))


def _workspace_key(cwd: Path | str | None) -> str:
    if cwd is None:
        return _normalize(Path.cwd())
    return _normalize(cwd)


def digest_text(text: str) -> str:
    # Normalize line endings so CRLF and LF files compare equal.
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha1(normalized.encode("utf-8", "ignore")).hexdigest()


@dataclass(frozen=True)
class FileSnapshot:
    """What a file looked like the last time the agent read or wrote it."""

    digest: str
    mtime_ns: int
    size: int

    def matches(self, content: str) -> bool:
        return self.digest == digest_text(content)


@dataclass
class WorkspaceSessionState:
    """Mutable state shared by every tool in one workspace session."""

    cwd: str
    read_paths: set[str] = field(default_factory=set)
    snapshots: dict[str, FileSnapshot] = field(default_factory=dict)
    dirty_code_files: set[str] = field(default_factory=set)
    modified_files: list[str] = field(default_factory=list)
    created_files: list[str] = field(default_factory=list)
    added_lines: dict[str, list[str]] = field(default_factory=dict)
    project_environment: str | None = None
    environment_generation: int = 0

    def reset(self) -> None:
        self.read_paths.clear()
        self.snapshots.clear()
        self.dirty_code_files.clear()
        self.modified_files.clear()
        self.created_files.clear()
        self.added_lines.clear()
        self.project_environment = None
        self.environment_generation += 1


def get_session_state(cwd: Path | str | None) -> WorkspaceSessionState:
    key = _workspace_key(cwd)
    with _LOCK:
        state = _STATES.get(key)
        if state is None:
            state = WorkspaceSessionState(cwd=key)
            _STATES[key] = state
        return state


def reset_session_state(cwd: Path | str | None = None) -> None:
    """Clear state for one workspace, or for every workspace when `cwd` is None."""
    with _LOCK:
        if cwd is None:
            _STATES.clear()
            return
        state = _STATES.get(_workspace_key(cwd))
        if state is not None:
            state.reset()


def is_code_file(path: Path | str) -> bool:
    name = Path(str(path)).name
    suffix = Path(name).suffix.lower()
    return suffix in CODE_EXTENSIONS


# -- read tracking and staleness ------------------------------------------


def mark_file_read(cwd: Path | str | None, path: Path | str, content: str | None = None) -> None:
    state = get_session_state(cwd)
    key = _normalize(path)
    with _LOCK:
        state.read_paths.add(key)
        state.snapshots[key] = _snapshot_for(path, content)


def was_file_read(cwd: Path | str | None, path: Path | str) -> bool:
    state = get_session_state(cwd)
    key = _normalize(path)
    with _LOCK:
        return key in state.read_paths


def _snapshot_for(path: Path | str, content: str | None) -> FileSnapshot:
    text = content
    mtime_ns = 0
    size = 0
    try:
        stat = Path(path).stat()
        mtime_ns = int(getattr(stat, "st_mtime_ns", 0) or 0)
        size = int(getattr(stat, "st_size", 0) or 0)
    except OSError:
        pass
    if text is None:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
            size = len(text.encode("utf-8", "ignore"))
        except OSError:
            text = ""
    return FileSnapshot(digest=digest_text(text or ""), mtime_ns=mtime_ns, size=size)


def record_file_snapshot(
    cwd: Path | str | None,
    path: Path | str,
    content: str | None = None,
) -> FileSnapshot:
    """Record what the agent last saw for a file (after read or write)."""
    state = get_session_state(cwd)
    key = _normalize(path)
    snapshot = _snapshot_for(path, content)
    with _LOCK:
        state.snapshots[key] = snapshot
        state.read_paths.add(key)
    return snapshot


def file_snapshot(cwd: Path | str | None, path: Path | str) -> FileSnapshot | None:
    state = get_session_state(cwd)
    key = _normalize(path)
    with _LOCK:
        return state.snapshots.get(key)


# -- modification / creation tracking -------------------------------------


def mark_file_modified(cwd: Path | str | None, path: Path | str) -> bool:
    """Record a modified file. Returns True when it is a code file."""
    state = get_session_state(cwd)
    key = _normalize(path)
    with _LOCK:
        if key not in state.modified_files:
            state.modified_files.append(key)
        if is_code_file(key):
            state.dirty_code_files.add(key)
            return True
    return False


def mark_file_created(cwd: Path | str | None, path: Path | str) -> None:
    state = get_session_state(cwd)
    key = _normalize(path)
    with _LOCK:
        if key not in state.created_files:
            state.created_files.append(key)


def created_files(cwd: Path | str | None) -> list[str]:
    state = get_session_state(cwd)
    with _LOCK:
        return list(state.created_files)


def record_added_lines(
    cwd: Path | str | None,
    path: Path | str,
    lines: Iterable[str],
) -> None:
    """Store only the lines a write added, so stub checks ignore old code."""
    state = get_session_state(cwd)
    key = _normalize(path)
    clean = [line for line in lines if line is not None]
    with _LOCK:
        existing = state.added_lines.get(key, [])
        state.added_lines[key] = (existing + clean)[-400:]


def added_lines(cwd: Path | str | None) -> dict[str, list[str]]:
    state = get_session_state(cwd)
    with _LOCK:
        return {path: list(lines) for path, lines in state.added_lines.items()}


def clear_added_lines(cwd: Path | str | None, paths: Iterable[str | Path] | None = None) -> None:
    state = get_session_state(cwd)
    with _LOCK:
        if paths is None:
            state.added_lines.clear()
            return
        for path in paths:
            state.added_lines.pop(_normalize(path), None)


def clear_dirty_code_files(
    cwd: Path | str | None,
    paths: Iterable[Path | str] | None = None,
) -> None:
    state = get_session_state(cwd)
    with _LOCK:
        if paths is None:
            state.dirty_code_files.clear()
            return
        for path in paths:
            state.dirty_code_files.discard(_normalize(path))


def dirty_code_files(cwd: Path | str | None) -> set[str]:
    state = get_session_state(cwd)
    with _LOCK:
        return set(state.dirty_code_files)


def modified_files(cwd: Path | str | None) -> list[str]:
    state = get_session_state(cwd)
    with _LOCK:
        return list(state.modified_files)


__all__ = [
    "CODE_EXTENSIONS",
    "FileSnapshot",
    "WorkspaceSessionState",
    "added_lines",
    "clear_added_lines",
    "clear_dirty_code_files",
    "created_files",
    "digest_text",
    "dirty_code_files",
    "file_snapshot",
    "get_session_state",
    "is_code_file",
    "mark_file_created",
    "mark_file_modified",
    "mark_file_read",
    "modified_files",
    "record_added_lines",
    "record_file_snapshot",
    "reset_session_state",
    "was_file_read",
]
