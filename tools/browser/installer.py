"""Cross-platform installer and release manifest handler for KRYTH Browser (bsk)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.error import URLError
from urllib.request import Request, urlopen

from packaging.version import InvalidVersion, Version

logger = logging.getLogger(__name__)

DEFAULT_MANIFEST_URL = (
    "https://github.com/navadeep0508/KRYTH-Browser/releases/latest/download/version.json"
)
MIN_SUPPORTED_VERSION = "0.5.0"

_SEMVER_RE = re.compile(r"(\d+\.\d+\.\d+(?:[-+._a-zA-Z0-9]*)?)")


class BrowserInstallError(RuntimeError):
    """Base error for KRYTH Browser installation failures."""


class UnsupportedPlatformError(BrowserInstallError):
    """Raised when the host OS or CPU architecture has no release asset."""


class ChecksumMismatchError(BrowserInstallError):
    """Raised when a downloaded archive fails SHA-256 verification."""


class UnsafeArchiveError(BrowserInstallError):
    """Raised when an archive contains path-traversal or unsafe link entries."""


@dataclass(frozen=True)
class ReleaseAsset:
    """Single platform or extension artifact from version.json."""

    key: str
    url: str
    sha256: str


@dataclass(frozen=True)
class ReleaseManifest:
    """Parsed KRYTH Browser release manifest (version.json)."""

    name: str
    version: str
    tag: str
    release_url: str
    assets: dict[str, ReleaseAsset]


@dataclass(frozen=True)
class InstalledBinary:
    """Metadata about a discovered bsk executable."""

    path: Path
    version: str | None
    managed: bool


def detect_platform_key(
    system_name: str | None = None,
    machine_name: str | None = None,
) -> str:
    """Map OS and architecture to the asset key used in version.json."""
    sys_raw = (system_name or platform.system()).strip().lower()
    arch_raw = (machine_name or platform.machine()).strip().lower()

    if sys_raw.startswith("win"):
        os_key = "windows"
    elif sys_raw == "darwin":
        os_key = "darwin"
    elif sys_raw == "linux":
        os_key = "linux"
    else:
        raise UnsupportedPlatformError(f"Unsupported operating system: {sys_raw}")

    if arch_raw in {"amd64", "x86_64", "x64"}:
        arch_key = "x64"
    elif arch_raw in {"arm64", "aarch64"}:
        arch_key = "arm64"
    else:
        raise UnsupportedPlatformError(
            f"Unsupported architecture '{arch_raw}' on {os_key}"
        )

    key = f"{os_key}-{arch_key}"
    if key == "windows-arm64":
        raise UnsupportedPlatformError(
            "Windows ARM64 is not supported by KRYTH Browser releases."
        )
    return key


def get_managed_browser_dir(override: Path | None = None) -> Path:
    """Return the user-writable KRYTH-managed browser directory."""
    if override is not None:
        return Path(override).expanduser().resolve()

    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "KRYTH" / "browser"
    if sys_name == "darwin":
        return Path.home() / "Library" / "Application Support" / "KRYTH" / "browser"

    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "kryth" / "browser"


def binary_filename() -> str:
    return "bsk.exe" if platform.system().lower().startswith("win") else "bsk"


def parse_version_output(raw: str) -> str | None:
    """Extract semantic version from `bsk --version` output."""
    match = _SEMVER_RE.search(raw or "")
    return match.group(1) if match else None


def is_version_compatible(installed: str | None, minimum: str = MIN_SUPPORTED_VERSION) -> bool:
    """Return True when installed version is >= minimum."""
    if not installed:
        return False
    try:
        return Version(installed) >= Version(minimum)
    except InvalidVersion:
        return False


def probe_binary_version(binary_path: Path, timeout: float = 10.0) -> str | None:
    """Execute `bsk --version` and return parsed version, or None on failure."""
    if not binary_path.is_file():
        return None
    try:
        proc = subprocess.run(
            [str(binary_path), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None

    combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
    if proc.returncode != 0 and not combined:
        return None
    return parse_version_output(combined)


def find_installed_binary(
    managed_dir: Path | None = None,
    timeout: float = 10.0,
) -> InstalledBinary | None:
    """Locate an existing `bsk` binary in the managed directory or system PATH."""
    target_dir = get_managed_browser_dir(managed_dir)
    managed_bin = target_dir / binary_filename()
    if managed_bin.is_file():
        version = probe_binary_version(managed_bin, timeout=timeout)
        if version is not None:
            return InstalledBinary(path=managed_bin, version=version, managed=True)

    system_bin = shutil.which("bsk")
    if system_bin:
        sys_path = Path(system_bin).resolve()
        version = probe_binary_version(sys_path, timeout=timeout)
        if version is not None:
            return InstalledBinary(path=sys_path, version=version, managed=False)

    return None


def fetch_release_manifest(
    manifest_url: str = DEFAULT_MANIFEST_URL,
    timeout: float = 15.0,
) -> ReleaseManifest:
    """Fetch and validate the official KRYTH Browser version.json manifest."""
    req = Request(
        manifest_url,
        headers={"User-Agent": "KRYTH-Agent/1.0", "Accept": "application/json"},
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise BrowserInstallError(
            f"Failed to retrieve KRYTH Browser release manifest from {manifest_url}: {exc}"
        ) from exc

    if not isinstance(payload, dict) or "version" not in payload or "assets" not in payload:
        raise BrowserInstallError("Invalid KRYTH Browser release manifest schema.")

    raw_assets = payload.get("assets") or {}
    assets: dict[str, ReleaseAsset] = {}
    for key, entry in raw_assets.items():
        if isinstance(entry, dict) and entry.get("url") and entry.get("sha256"):
            assets[key] = ReleaseAsset(
                key=key,
                url=str(entry["url"]),
                sha256=str(entry["sha256"]).lower().strip(),
            )

    return ReleaseManifest(
        name=str(payload.get("name", "bsk")),
        version=str(payload["version"]),
        tag=str(payload.get("tag", f"cli-v{payload['version']}")),
        release_url=str(payload.get("release_url", "")),
        assets=assets,
    )


def compute_sha256(file_path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def download_verified_file(
    url: str,
    expected_sha256: str,
    dest_path: Path,
    timeout: float = 60.0,
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    """Stream-download a URL to a temp file, verify SHA-256, and move to dest_path."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(
        prefix=".download_", suffix=".part", dir=str(dest_path.parent)
    )
    tmp_path = Path(tmp_name)
    os.close(tmp_fd)

    try:
        req = Request(url, headers={"User-Agent": "KRYTH-Agent/1.0"})
        digest = hashlib.sha256()
        downloaded = 0
        with urlopen(req, timeout=timeout) as resp, open(tmp_path, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)

        if downloaded == 0:
            raise BrowserInstallError(f"Downloaded empty artifact from {url}")

        actual_sha256 = digest.hexdigest().lower()
        expected_clean = expected_sha256.lower().strip()
        if actual_sha256 != expected_clean:
            raise ChecksumMismatchError(
                f"SHA-256 verification failed for {url}: "
                f"expected {expected_clean}, got {actual_sha256}"
            )

        if progress_callback:
            progress_callback(f"Verified SHA-256 ({actual_sha256[:12]}...)")

        os.replace(tmp_path, dest_path)
        return dest_path
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _validate_member_path(target_root: Path, member_name: str) -> Path:
    """Resolve an archive member path and reject any directory traversal."""
    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise UnsafeArchiveError(f"Archive entry uses absolute path: {member_name}")
    dest = (target_root / normalized).resolve()
    root_resolved = target_root.resolve()
    try:
        dest.relative_to(root_resolved)
    except ValueError as exc:
        raise UnsafeArchiveError(
            f"Archive entry escapes target directory: {member_name}"
        ) from exc
    return dest


def extract_archive_safely(archive_path: Path, dest_dir: Path) -> list[Path]:
    """Safely extract a .zip or .tar.gz archive, blocking path traversal and links."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    lower_name = archive_path.name.lower()

    if lower_name.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                target = _validate_member_path(dest_dir, info.filename)
                # Reject symlinks encoded in unix external_attr
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise UnsafeArchiveError(
                        f"Archive contains disallowed symlink: {info.filename}"
                    )
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted.append(target)
        return extracted

    if lower_name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                target = _validate_member_path(dest_dir, member.name)
                if member.issym() or member.islnk():
                    raise UnsafeArchiveError(
                        f"Archive contains disallowed link entry: {member.name}"
                    )
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    with src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted.append(target)
        return extracted

    raise BrowserInstallError(f"Unsupported archive format: {archive_path.name}")


class BrowserInstaller:
    """Manages verified installation and updates of the KRYTH Browser (`bsk`) CLI."""

    def __init__(
        self,
        managed_dir: Path | None = None,
        manifest_url: str = DEFAULT_MANIFEST_URL,
        min_version: str = MIN_SUPPORTED_VERSION,
        auto_update: bool = False,
        timeout: float = 60.0,
    ) -> None:
        self.managed_dir = get_managed_browser_dir(managed_dir)
        self.manifest_url = manifest_url
        self.min_version = min_version
        self.auto_update = auto_update
        self.timeout = timeout

    @property
    def managed_binary_path(self) -> Path:
        return self.managed_dir / binary_filename()

    @property
    def extension_dir(self) -> Path:
        return self.managed_dir / "extension"

    def get_installed(self) -> InstalledBinary | None:
        return find_installed_binary(self.managed_dir, timeout=min(self.timeout, 10.0))

    def ensure_installed(
        self,
        progress_callback: Callable[[str], None] | None = None,
    ) -> InstalledBinary:
        """Ensure a compatible `bsk` binary is installed, downloading if missing/outdated."""
        existing = self.get_installed()
        if existing and is_version_compatible(existing.version, self.min_version):
            if not self.auto_update:
                return existing
            # If auto_update is enabled, check manifest; keep existing if check fails.
            try:
                manifest = fetch_release_manifest(self.manifest_url, timeout=15.0)
                if is_version_compatible(existing.version, manifest.version):
                    return existing
            except BrowserInstallError as exc:
                logger.warning(f"Auto-update check failed; keeping {existing.version}: {exc}")
                return existing
        else:
            manifest = fetch_release_manifest(self.manifest_url, timeout=15.0)

        platform_key = detect_platform_key()
        asset = manifest.assets.get(platform_key)
        if asset is None:
            raise UnsupportedPlatformError(
                f"No release asset found for platform '{platform_key}' in manifest {manifest.version}"
            )

        if progress_callback:
            progress_callback(f"Downloading KRYTH Browser v{manifest.version} ({platform_key})...")

        self.managed_dir.mkdir(parents=True, exist_ok=True)
        staging_dir = Path(tempfile.mkdtemp(prefix=".bsk_stage_", dir=str(self.managed_dir)))
        backup_path: Path | None = None
        target_bin = self.managed_binary_path

        try:
            archive_name = Path(asset.url).name or f"bsk-{platform_key}.zip"
            archive_path = staging_dir / archive_name
            download_verified_file(
                asset.url,
                asset.sha256,
                archive_path,
                timeout=self.timeout,
                progress_callback=progress_callback,
            )

            extract_dir = staging_dir / "extracted"
            extracted_files = extract_archive_safely(archive_path, extract_dir)

            exe_name = binary_filename()
            candidates = [p for p in extracted_files if p.name.lower() == exe_name.lower()]
            if not candidates:
                raise BrowserInstallError(
                    f"Extracted archive did not contain '{exe_name}'."
                )
            staged_bin = candidates[0]

            if not platform.system().lower().startswith("win"):
                staged_bin.chmod(staged_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            verified_version = probe_binary_version(staged_bin, timeout=10.0)
            if not is_version_compatible(verified_version, self.min_version):
                raise BrowserInstallError(
                    f"Installed binary failed verification (version={verified_version!r})."
                )

            if target_bin.exists():
                backup_path = self.managed_dir / f"{exe_name}.bak"
                os.replace(target_bin, backup_path)

            os.replace(staged_bin, target_bin)

            # Write local metadata cache
            meta_path = self.managed_dir / "install_meta.json"
            meta_path.write_text(
                json.dumps(
                    {
                        "version": verified_version,
                        "tag": manifest.tag,
                        "platform": platform_key,
                        "sha256": asset.sha256,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            if backup_path and backup_path.exists():
                try:
                    backup_path.unlink()
                except OSError:
                    pass

            if progress_callback:
                progress_callback(f"Browser CLI installed and verified (v{verified_version}).")

            return InstalledBinary(path=target_bin, version=verified_version, managed=True)

        except Exception:
            if backup_path and backup_path.exists() and not target_bin.exists():
                try:
                    os.replace(backup_path, target_bin)
                except OSError:
                    pass
            if existing and is_version_compatible(existing.version, self.min_version):
                logger.warning("Update failed; retaining existing compatible binary.")
                return existing
            raise
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

    def ensure_extension_files(
        self,
        progress_callback: Callable[[str], None] | None = None,
    ) -> Path | None:
        """Download and verify the unpacked browser extension archive if available."""
        manifest_path = self.extension_dir / "manifest.json"
        if manifest_path.is_file():
            return self.extension_dir

        try:
            manifest = fetch_release_manifest(self.manifest_url, timeout=15.0)
        except BrowserInstallError:
            return None

        asset = manifest.assets.get("browser-extension")
        if asset is None:
            return None

        self.managed_dir.mkdir(parents=True, exist_ok=True)
        staging_dir = Path(tempfile.mkdtemp(prefix=".ext_stage_", dir=str(self.managed_dir)))
        try:
            archive_path = staging_dir / "browser-extension.zip"
            download_verified_file(
                asset.url,
                asset.sha256,
                archive_path,
                timeout=self.timeout,
                progress_callback=progress_callback,
            )
            extract_dir = staging_dir / "extracted"
            extract_archive_safely(archive_path, extract_dir)

            # Handle zip that wraps everything inside a single top-level folder
            ext_root = extract_dir
            if not (ext_root / "manifest.json").is_file():
                subdirs = [d for d in extract_dir.iterdir() if d.is_dir()]
                if len(subdirs) == 1 and (subdirs[0] / "manifest.json").is_file():
                    ext_root = subdirs[0]

            if self.extension_dir.exists():
                shutil.rmtree(self.extension_dir, ignore_errors=True)
            shutil.move(str(ext_root), str(self.extension_dir))
            return self.extension_dir
        except Exception as exc:
            logger.warning(f"Failed to stage browser extension files: {exc}")
            return None
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)
