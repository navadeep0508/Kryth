"""Reliable file uploads through Patchright `set_input_files`."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Iterable

from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode


def validate_upload_paths(paths: Iterable[str | Path], allowed_roots: Iterable[Path]) -> list[Path]:
    """Validate every upload path against the authorized local roots.

    Pages can never request arbitrary filesystem paths: each resolved path must
    stay inside one of the explicitly allowed roots and must be an existing
    regular file.
    """
    roots: list[Path] = []
    for root in allowed_roots:
        try:
            roots.append(Path(root).resolve())
        except OSError:
            continue
    if not roots:
        raise BrowserError(
            BrowserErrorCode.UPLOAD_PATH_NOT_ALLOWED,
            "No authorized upload folders are configured.",
            operation="uploads.validate",
            recoverable=False,
        )
    raw_paths = [str(p) for p in paths if str(p).strip()]
    if not raw_paths:
        raise BrowserError(
            BrowserErrorCode.UPLOAD_FILE_NOT_FOUND,
            "At least one local file path is required.",
            operation="uploads.validate",
            recoverable=False,
        )
    validated: list[Path] = []
    for raw in raw_paths:
        try:
            candidate = Path(raw).expanduser().resolve()
        except (OSError, ValueError) as exc:
            raise BrowserError(
                BrowserErrorCode.UPLOAD_PATH_NOT_ALLOWED,
                f"Invalid upload path '{raw}': {exc}",
                operation="uploads.validate",
                recoverable=False,
            ) from exc
        if not any(candidate == root or candidate.is_relative_to(root) for root in roots):
            raise BrowserError(
                BrowserErrorCode.UPLOAD_PATH_NOT_ALLOWED,
                f"Upload path '{candidate}' is outside the authorized folders.",
                operation="uploads.validate",
                recoverable=False,
            )
        if not candidate.is_file():
            raise BrowserError(
                BrowserErrorCode.UPLOAD_FILE_NOT_FOUND,
                f"Upload file does not exist: '{candidate}'.",
                operation="uploads.validate",
                recoverable=False,
            )
        validated.append(candidate)
    return validated


def _is_navigation_race(exc: Exception) -> bool:
    lowered = str(exc).lower()
    return any(
        marker in lowered
        for marker in (
            "execution context was destroyed",
            "navigating to",
            "frame was detached",
            "cannot find context",
        )
    )


def _is_stale_node_error(exc: Exception) -> bool:
    """True when the element/node vanished between lookup and file assignment."""
    lowered = str(exc).lower()
    return any(
        marker in lowered
        for marker in (
            "could not find node with given id",
            "no node with given id",
            "node is detached",
            "element is not attached",
            "node is not an element",
            "stale element",
        )
    )


def _retryable_resolution_error(exc: Exception) -> bool:
    return _is_navigation_race(exc) or _is_stale_node_error(exc)


async def set_input_files(
    page: Any,
    *,
    selector: str,
    paths: Iterable[str | Path],
    allowed_roots: Iterable[Path],
    timeout_ms: int = 15_000,
) -> dict[str, Any]:
    """Upload one or more validated files into a file input element.

    Uses `locator.set_input_files`, which never opens a native Windows file
    picker. A navigation race is retried once after the new document loads.
    """
    if not selector or not selector.strip():
        raise BrowserError(
            BrowserErrorCode.SELECTOR_NOT_FOUND,
            "A file input selector is required.",
            operation="uploads.set_input_files",
            recoverable=False,
        )
    validated = validate_upload_paths(paths, allowed_roots)
    file_list = [str(path) for path in validated]
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            locator = page.locator(selector).first
            await locator.wait_for(state="attached", timeout=timeout_ms)
            # Verify the target is an actual <input type="file"> before
            # assigning files. This catches wrong selectors with a clear error
            # instead of a generic CDP/Patchright failure.
            try:
                target = await locator.evaluate(
                    "(el) => ({ tag: (el.tagName || '').toLowerCase(), type: (el.type || '').toLowerCase(), multiple: !!el.multiple })",
                    timeout=timeout_ms,
                )
            except Exception:
                target = None
            if isinstance(target, dict) and target.get("tag"):
                if target.get("tag") != "input" or target.get("type") != "file":
                    raise BrowserError(
                        BrowserErrorCode.UPLOAD_FAILED,
                        f"Selector '{selector}' is not a file input (found <{target.get('tag')} type='{target.get('type')}'>).",
                        operation="uploads.set_input_files",
                        recoverable=False,
                    )
                if len(validated) > 1 and not target.get("multiple"):
                    raise BrowserError(
                        BrowserErrorCode.UPLOAD_FAILED,
                        f"File input '{selector}' does not support multiple files.",
                        operation="uploads.set_input_files",
                        recoverable=False,
                    )
            await locator.set_input_files(file_list, timeout=timeout_ms)
            await asyncio.sleep(0)
            return {
                "ok": True,
                "selector": selector,
                "count": len(validated),
                "files": [
                    {"path": str(path), "name": path.name, "size": path.stat().st_size}
                    for path in validated
                ],
                "attempts": attempt + 1,
            }
        except BrowserError:
            raise
        except Exception as exc:
            last_error = exc
            if attempt == 0 and _retryable_resolution_error(exc):
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
                except Exception:
                    pass
                # Re-resolve against the current document on the next attempt.
                continue
            break
    message = str(last_error) if last_error is not None else "unknown error"
    lowered = message.lower()
    if "timeout" in lowered:
        raise BrowserError(
            BrowserErrorCode.ACTION_TIMEOUT,
            f"Timed out waiting for file input '{selector}': {message}",
            operation="uploads.set_input_files",
            recoverable=True,
        )
    raise BrowserError(
        BrowserErrorCode.UPLOAD_FAILED,
        f"Upload into '{selector}' failed: {message}",
        operation="uploads.set_input_files",
        recoverable=False,
    )
