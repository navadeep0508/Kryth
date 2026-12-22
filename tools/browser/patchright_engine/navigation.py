"""Navigation helpers for a Patchright page."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode

_ALLOWED_SCHEMES = {"http", "https", "file", "about", "data"}


def validate_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if not url:
        raise BrowserError(
            BrowserErrorCode.INVALID_URL,
            "URL is required.",
            operation="navigation.validate_url",
            recoverable=False,
        )
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        if "." in url and " " not in url and ":" not in url.split("/", 1)[0]:
            return f"https://{url}"
        raise BrowserError(
            BrowserErrorCode.INVALID_URL,
            f"Unsupported URL scheme: '{parsed.scheme or '(none)'}'. Use http, https, file or about.",
            operation="navigation.validate_url",
            recoverable=False,
        )
    return url


async def page_state(page: Any) -> dict[str, Any]:
    title = ""
    ready_state = ""
    try:
        title = await page.title()
    except Exception:
        title = ""
    try:
        ready_state = await page.evaluate("() => document.readyState")
    except Exception:
        ready_state = ""
    return {"url": page.url, "title": title, "ready_state": ready_state}


async def navigate(page: Any, url: str, *, timeout_ms: int = 30_000) -> dict[str, Any]:
    target = validate_url(url)
    try:
        response = await page.goto(target, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as exc:
        name = type(exc).__name__.lower()
        if "timeout" in name:
            raise BrowserError(
                BrowserErrorCode.NAVIGATION_TIMEOUT,
                f"Navigation to {target} timed out after {timeout_ms}ms.",
                operation="navigation.navigate",
                recoverable=True,
                details={"url": target},
            ) from exc
        raise BrowserError(
            BrowserErrorCode.NAVIGATION_FAILED,
            f"Navigation to {target} failed: {exc}",
            operation="navigation.navigate",
            recoverable=True,
            details={"url": target},
        ) from exc
    state = await page_state(page)
    state["status"] = getattr(response, "status", None) if response is not None else None
    return state


async def back(page: Any, *, timeout_ms: int = 15_000) -> dict[str, Any]:
    try:
        await page.go_back(wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.NAVIGATION_FAILED,
            f"Back navigation failed: {exc}",
            operation="navigation.back",
            recoverable=True,
        ) from exc
    return await page_state(page)


async def forward(page: Any, *, timeout_ms: int = 15_000) -> dict[str, Any]:
    try:
        await page.go_forward(wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.NAVIGATION_FAILED,
            f"Forward navigation failed: {exc}",
            operation="navigation.forward",
            recoverable=True,
        ) from exc
    return await page_state(page)


async def reload(page: Any, *, timeout_ms: int = 30_000) -> dict[str, Any]:
    try:
        await page.reload(wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.NAVIGATION_FAILED,
            f"Reload failed: {exc}",
            operation="navigation.reload",
            recoverable=True,
        ) from exc
    return await page_state(page)
