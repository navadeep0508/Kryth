"""File upload helpers for KRYTH Browser (Phase 6)."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

DEFAULT_MAX_UPLOAD_BYTES = 100 * 1024 * 1024


class UploadStatus(str, Enum):
    PENDING_SELECTION = "pending_selection"
    SELECTED = "selected"
    UPLOADING = "uploading"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class FileSelection:
    path: str
    name: str = ""
    size: int | None = None
    exists: bool = False
    allowed: bool = True
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_file_path(path: Any, *, max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
                      allowed_roots: list[str] | None = None) -> FileSelection:
    """Validate a candidate upload path."""
    p_str = str(path or "").strip()
    sel = FileSelection(path=p_str, name=os.path.basename(p_str))
    if not p_str:
        sel.allowed = False
        sel.reason = "Empty path."
        return sel
    try:
        p = Path(p_str)
    except Exception:
        sel.allowed = False
        sel.reason = "Invalid path."
        return sel
    # traversal
    if any(part == ".." for part in p.parts):
        sel.allowed = False
        sel.reason = "Path traversal not allowed."
        return sel
    if not p.exists() or not p.is_file():
        sel.exists = False
        sel.allowed = False
        sel.reason = "File does not exist."
        return sel
    sel.exists = True
    try:
        size = p.stat().st_size
    except OSError:
        size = None
    sel.size = size
    if size is not None and size > max_bytes:
        sel.allowed = False
        sel.reason = f"File too large ({size} bytes > {max_bytes})."
        return sel
    if allowed_roots:
        resolved = p.resolve()
        ok = False
        for root in allowed_roots:
            try:
                r = Path(root).resolve()
                if resolved == r or r in resolved.parents:
                    ok = True
                    break
            except Exception:
                continue
        if not ok:
            sel.allowed = False
            sel.reason = "File outside allowed roots."
            return sel
    return sel


def validate_file_selection(paths: Any, *, max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
                           allowed_roots: list[str] | None = None,
                           multiple: bool = True) -> list[FileSelection]:
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, (list, tuple)):
        paths = []
    if not multiple and len(paths) > 1:
        paths = [paths[0]]
    return [validate_file_path(p, max_bytes=max_bytes, allowed_roots=allowed_roots) for p in paths]


__all__ = [
    "DEFAULT_MAX_UPLOAD_BYTES",
    "UploadStatus",
    "FileSelection",
    "validate_file_path",
    "validate_file_selection",
]
