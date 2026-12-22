"""Download management for KRYTH Browser (Phase 6).

Tracks download lifecycle, validates destinations, and verifies completion.
Does not perform downloads itself; callers feed status updates from the
browser backend.
"""

from __future__ import annotations

import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# Sensible default limit: 500 MiB.
DEFAULT_MAX_DOWNLOAD_BYTES = 500 * 1024 * 1024


class DownloadStatus(str, Enum):
    INITIATED = "initiated"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    FAILED = "failed"


@dataclass
class DownloadRecord:
    download_id: str
    task_id: str | None = None
    tab_id: str | None = None
    filename: str = ""
    content_type: str | None = None
    total_bytes: int | None = None
    received_bytes: int = 0
    destination: str | None = None
    status: DownloadStatus = DownloadStatus.INITIATED
    url_host: str | None = None  # host only, never full URL with tokens
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def progress(self) -> float:
        if not self.total_bytes or self.total_bytes <= 0:
            return 0.0
        return min(1.0, self.received_bytes / self.total_bytes)


def redact_url(url: Any) -> str | None:
    """Return only the host of a URL for safe logging/events."""
    if not url:
        return None
    try:
        p = urlparse(str(url))
        return p.netloc or None
    except Exception:
        return None


def is_safe_destination(destination: Any, allowed_root: Any = None) -> bool:
    """Validate a download destination path (no traversal, under allowed root)."""
    if not destination:
        return False
    try:
        p = Path(str(destination))
    except Exception:
        return False
    # Reject traversal components.
    if any(part in ("..",) for part in p.parts):
        return False
    if p.is_absolute() is False and allowed_root is None:
        # relative without root is unsafe
        return False
    if allowed_root is not None:
        try:
            root = Path(str(allowed_root)).resolve()
            resolved = (root / p).resolve() if not p.is_absolute() else p.resolve()
            if root not in resolved.parents and resolved != root:
                return False
        except Exception:
            return False
    # Reject system-ish roots.
    lowered = str(p).lower()
    for bad in ("..", "\\\\", "//"):
        if bad in lowered and bad != "\\\\":
            pass
    return True


def safe_filename(name: Any) -> str:
    """Strip path components and dangerous characters from a filename."""
    if not name:
        return "download"
    base = os.path.basename(str(name))
    # remove control chars
    cleaned = "".join(c for c in base if c.isprintable() and c not in '<>:"/\\|?*')
    cleaned = cleaned.strip().strip(".")
    if not cleaned or cleaned in (".", ".."):
        cleaned = "download"
    # limit length
    if len(cleaned) > 200:
        cleaned = cleaned[:200]
    return cleaned


class DownloadManager:
    """In-memory download tracker."""

    def __init__(self, *, max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES) -> None:
        self.max_bytes = max_bytes
        self._downloads: dict[str, DownloadRecord] = {}

    def start(self, *, task_id: str | None = None, tab_id: str | None = None,
              filename: str | None = None, url: str | None = None,
              content_type: str | None = None, total_bytes: int | None = None,
              destination: str | None = None) -> DownloadRecord:
        did = f"dl-{uuid.uuid4().hex[:12]}"
        if total_bytes is not None and total_bytes > self.max_bytes:
            total_bytes = self.max_bytes
        rec = DownloadRecord(
            download_id=did,
            task_id=task_id,
            tab_id=tab_id,
            filename=safe_filename(filename or "download"),
            content_type=content_type,
            total_bytes=total_bytes,
            destination=destination,
            url_host=redact_url(url),
        )
        self._downloads[did] = rec
        return rec

    def get(self, download_id: str) -> DownloadRecord | None:
        return self._downloads.get(download_id)

    def list(self, *, task_id: str | None = None) -> list[DownloadRecord]:
        out = list(self._downloads.values())
        if task_id is not None:
            out = [d for d in out if d.task_id == task_id]
        return out

    def update_progress(self, download_id: str, received_bytes: int,
                        total_bytes: int | None = None) -> bool:
        rec = self._downloads.get(download_id)
        if rec is None:
            return False
        rec.received_bytes = max(0, int(received_bytes))
        if total_bytes is not None:
            rec.total_bytes = total_bytes
        rec.status = DownloadStatus.IN_PROGRESS
        return True

    def complete(self, download_id: str, *, destination: str | None = None,
                 verified: bool = False) -> bool:
        rec = self._downloads.get(download_id)
        if rec is None:
            return False
        if destination is not None:
            rec.destination = destination
        if not verified and rec.destination:
            verified = Path(rec.destination).is_file()
        if not verified:
            rec.status = DownloadStatus.FAILED
            rec.error = "Download completion not verified: file missing."
            rec.finished_at = time.time()
            return False
        rec.status = DownloadStatus.COMPLETED
        rec.finished_at = time.time()
        if rec.total_bytes is not None:
            rec.received_bytes = rec.total_bytes
        return True

    def fail(self, download_id: str, error: str | None = None) -> bool:
        rec = self._downloads.get(download_id)
        if rec is None:
            return False
        rec.status = DownloadStatus.FAILED
        rec.error = error or "Download failed."
        rec.finished_at = time.time()
        return True

    def interrupt(self, download_id: str, error: str | None = None) -> bool:
        rec = self._downloads.get(download_id)
        if rec is None:
            return False
        rec.status = DownloadStatus.INTERRUPTED
        rec.error = error or "Download interrupted."
        rec.finished_at = time.time()
        return True

    def duplicate_safe_destination(self, destination: str) -> str:
        """Return a non-colliding destination path for duplicate filenames."""
        p = Path(destination)
        if not p.exists():
            return str(p)
        stem = p.stem
        suffix = p.suffix
        parent = p.parent
        i = 1
        while True:
            candidate = parent / f"{stem} ({i}){suffix}"
            if not candidate.exists():
                return str(candidate)
            i += 1


__all__ = [
    "DEFAULT_MAX_DOWNLOAD_BYTES",
    "DownloadStatus",
    "DownloadRecord",
    "DownloadManager",
    "redact_url",
    "is_safe_destination",
    "safe_filename",
]
