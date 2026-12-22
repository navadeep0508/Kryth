"""Controlled download handling for the Patchright browser engine."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str, fallback: str = "download.bin") -> str:
    base = Path(str(name or "")).name.strip()
    base = _UNSAFE_NAME.sub("_", base).strip("._")
    return (base or fallback)[:200]


async def save_download(download: Any, downloads_dir: Path, filename: str | None = None) -> dict[str, Any]:
    """Persist a Patchright Download inside the controlled downloads folder."""
    directory = Path(downloads_dir)
    directory.mkdir(parents=True, exist_ok=True)
    suggested = filename or getattr(download, "suggested_filename", None) or "download.bin"
    safe_name = sanitize_filename(suggested)
    target = (directory / safe_name).resolve()
    if not target.is_relative_to(directory.resolve()):
        raise BrowserError(
            BrowserErrorCode.DOWNLOAD_FAILED,
            "Download filename escapes the downloads folder.",
            operation="downloads.save",
            recoverable=False,
        )
    try:
        await download.save_as(str(target))
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.DOWNLOAD_FAILED,
            f"Could not save download: {exc}",
            operation="downloads.save",
            recoverable=True,
        ) from exc
    data = target.read_bytes()
    return {
        "ok": True,
        "path": str(target),
        "filename": safe_name,
        "bytes": len(data),
        "suggested_filename": getattr(download, "suggested_filename", None),
    }


async def download_after_action(
    page: Any,
    *,
    downloads_dir: Path,
    trigger: Any,
    filename: str | None = None,
    timeout_ms: int = 20_000,
) -> dict[str, Any]:
    """Run `trigger` inside a download expectation and save the file."""
    try:
        async with page.expect_download(timeout=timeout_ms) as download_info:
            await trigger()
        download = await download_info.value
    except BrowserError:
        raise
    except Exception as exc:
        code = (
            BrowserErrorCode.ACTION_TIMEOUT
            if "timeout" in type(exc).__name__.lower()
            else BrowserErrorCode.DOWNLOAD_FAILED
        )
        raise BrowserError(
            code,
            f"Download did not start: {exc}",
            operation="downloads.download",
            recoverable=True,
        ) from exc
    return await save_download(download, downloads_dir, filename)
