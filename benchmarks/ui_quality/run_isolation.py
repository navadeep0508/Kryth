"""Per-run artifact isolation so two benchmark runs cannot mix evidence.

Every case, generation and refinement gets its own directory. A run holds a
lock for its case and pass, so a second run on the same case fails loudly
instead of writing into the same files. Baseline and earlier-phase evidence is
frozen: nothing may write into those directories.

The manifest records the identity of what was rendered (HTML SHA-256), how it
was rendered (model, viewport, DPR) and what came back (screenshot SHA-256).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# Directory names whose evidence must never be rewritten.
FROZEN_DIR_NAMES = frozenset({"baseline", "phase30", "frozen"})


class ArtifactError(RuntimeError):
    """Base class for artifact-safety failures."""


class ConcurrentRunError(ArtifactError):
    """Raised when another run already holds this case/pass lock."""


class ArtifactChangedError(ArtifactError):
    """Raised when the rendered HTML is not the file that was hashed."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    """Hash a file, raising if it is missing (a missing artifact is not a run)."""
    file_path = Path(path)
    if not file_path.is_file():
        raise ArtifactError(f"Artifact does not exist: {file_path}")
    return sha256_bytes(file_path.read_bytes())


def is_frozen(path: str | Path) -> bool:
    """True when a path sits under a frozen evidence directory."""
    parts = {part.lower() for part in Path(path).resolve().parts}
    return bool(parts & FROZEN_DIR_NAMES)


def assert_not_frozen(path: str | Path) -> None:
    if is_frozen(path):
        raise ArtifactError(
            f"Refusing to write into frozen evidence: {Path(path)}. "
            "Frozen baseline/phase evidence is read-only."
        )


class CaseLock:
    """Exclusive lock for one case/pass, held for the whole run.

    Uses ``O_CREAT | O_EXCL`` so the check and the creation are one atomic
    step on every supported filesystem.
    """

    def __init__(self, lock_root: str | Path, case_id: str, pass_name: str) -> None:
        self.path = Path(lock_root) / f"{case_id}__{pass_name}.lock"
        self._fd: int | None = None
        self.case_id = case_id
        self.pass_name = pass_name

    def __enter__(self) -> "CaseLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            holder = ""
            try:
                holder = self.path.read_text(encoding="utf-8").strip()
            except OSError:
                holder = "unknown holder"
            raise ConcurrentRunError(
                f"Case {self.case_id!r} pass {self.pass_name!r} is already running "
                f"({self.path.name}: {holder}). Refusing to overwrite its artifacts."
            ) from exc
        os.write(self._fd, f"pid={os.getpid()} started={time.strftime('%Y-%m-%dT%H:%M:%S')}".encode())
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def new_run_id() -> str:
    """Filesystem-safe, sortable, unique run identifier."""
    return f"{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"


def allocate_run_dir(root: str | Path, case_id: str, pass_name: str) -> Path:
    """Create a fresh directory for one run; never reuse an existing one."""
    base = Path(root) / case_id / pass_name
    base.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        candidate = base / new_run_id()
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate
    raise ArtifactError(f"Could not allocate a unique run directory under {base}")


def verify_html_unchanged(path: str | Path, expected_sha256: str) -> None:
    """Fail when the HTML file changed while the run was in progress."""
    actual = sha256_file(path)
    if actual != expected_sha256:
        raise ArtifactChangedError(
            f"HTML artifact changed during the run: {Path(path)} is now {actual[:16]}… "
            f"but the run started with {expected_sha256[:16]}…"
        )


def write_json_atomic(path: str | Path, payload: Any) -> Path:
    """Write JSON through a temp file so a crash cannot leave half a record."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)
    return target


@dataclass
class CaptureManifest:
    """Identity of one capture run and of every file it produced."""

    case_id: str
    run_id: str
    pass_name: str
    html_path: str
    html_sha256: str
    html_bytes: int
    captured_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))
    generation_id: str | None = None
    model: str | None = None
    viewports: list[dict[str, Any]] = field(default_factory=list)
    html_sha256_after: str | None = None
    html_unchanged: bool | None = None
    problems: list[str] = field(default_factory=list)

    def add_viewport(
        self,
        *,
        label: str,
        css_viewport: dict[str, Any],
        device_pixel_ratio: float | None,
        screenshot_path: str | None,
        screenshot_sha256: str | None,
        screenshot_bytes: int | None,
        ok: bool,
        extra: dict[str, Any] | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "label": label,
            "css_viewport": css_viewport,
            "device_pixel_ratio": device_pixel_ratio,
            "screenshot_path": screenshot_path,
            "screenshot_sha256": screenshot_sha256,
            "screenshot_bytes": screenshot_bytes,
            "ok": ok,
        }
        if extra:
            entry.update(extra)
        self.viewports.append(entry)

    @property
    def complete(self) -> bool:
        return self.html_unchanged is True and not self.problems and all(v.get("ok") for v in self.viewports)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["complete"] = self.complete
        return data


__all__ = [
    "ArtifactError",
    "ArtifactChangedError",
    "CaseLock",
    "CaptureManifest",
    "ConcurrentRunError",
    "FROZEN_DIR_NAMES",
    "allocate_run_dir",
    "assert_not_frozen",
    "is_frozen",
    "new_run_id",
    "sha256_bytes",
    "sha256_file",
    "verify_html_unchanged",
    "write_json_atomic",
]
