"""Durable approval audit trail.

Every approval decision is appended to a JSONL file under the KRYTH data
directory so a decision can be reconstructed after the process exits. The log
never stores credentials: every field value is passed through secret redaction
before being written. The log is rotated once it exceeds the configured maximum
size, and only a bounded number of rotated files are retained.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from safety.redact import redact_value


DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # 5 MiB
DEFAULT_MAX_FILES = 5  # keep the active log plus 4 rotations


def _default_path() -> Path:
    try:
        from config.loader import get_data_dir

        return Path(get_data_dir()) / "audit" / "approvals.jsonl"
    except Exception:  # pragma: no cover - data dir must not break approvals
        return Path("kryth-approvals.jsonl")


class ApprovalAuditLog:
    """Append-only JSONL log of approval requests and decisions.

    Records are redacted before being persisted so secrets never appear in the
    log. The active file is rotated when it exceeds ``max_bytes``; at most
    ``max_files`` rotated files are kept.
    """

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        max_files: int = DEFAULT_MAX_FILES,
    ) -> None:
        self.path = Path(path) if path is not None else _default_path()
        self.max_bytes = int(max_bytes)
        self.max_files = max(max_files, 1)

    def record(self, event: str, **fields: Any) -> None:
        """Write one redacted audit record. Never raises."""

        payload: dict[str, Any] = {
            "ts": time.time(),
            "event": event,
        }
        for key, value in fields.items():
            payload[key] = redact_value(value)

        try:
            self._maybe_rotate()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
            if os.name != "nt":
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    pass
        except Exception:
            # Auditing must never take the turn down.
            pass

    def _maybe_rotate(self) -> None:
        """Rotate the active log once it exceeds max_bytes."""

        try:
            if not self.path.exists():
                return
            if self.path.stat().st_size < self.max_bytes:
                return
        except OSError:
            return

        # Shift existing rotations: max_files-1 ... 1, then move active to .1.
        for index in range(self.max_files - 1, 0, -1):
            src = self.path.with_suffix(self.path.suffix + f".{index}")
            dst = self.path.with_suffix(self.path.suffix + f".{index + 1}")
            if src.exists():
                if index + 1 > self.max_files:
                    try:
                        src.unlink()
                    except OSError:
                        pass
                    continue
                try:
                    if dst.exists():
                        dst.unlink()
                    src.replace(dst)
                except OSError:
                    pass
        try:
            rotated = self.path.with_suffix(self.path.suffix + ".1")
            if rotated.exists():
                rotated.unlink()
            self.path.replace(rotated)
        except OSError:
            pass

    def read(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Read records back, newest last. Used by tests and diagnostics."""

        if not self.path.is_file():
            return []
        records: list[dict[str, Any]] = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        except OSError:
            return []
        if limit is not None:
            return records[-limit:]
        return records


__all__ = ["ApprovalAuditLog", "DEFAULT_MAX_BYTES", "DEFAULT_MAX_FILES"]
