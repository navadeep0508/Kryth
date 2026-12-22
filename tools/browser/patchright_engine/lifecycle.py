"""Patchright browser lifecycle: launch, reuse, persistent context, recovery."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from tools.browser.patchright_engine.config import BrowserConfig
from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode

logger = logging.getLogger(__name__)


class BrowserLifecycle:
    """Owns one Patchright browser process and context; reuses them across operations."""

    def __init__(self, config: BrowserConfig | None = None) -> None:
        self.config = config or BrowserConfig()
        self._playwright: Any = None
        self._playwright_manager: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._launched = False
        self._persistent = False
        self._cdp_attached = False
        self._crash_events: list[str] = []

    @property
    def launched(self) -> bool:
        return self._launched

    @property
    def cdp_attached(self) -> bool:
        """True when this lifecycle is attached to an existing browser via CDP."""
        return self._cdp_attached

    @property
    def browser(self) -> Any:
        return self._browser

    @property
    def context(self) -> Any:
        if not self._launched or self._context is None:
            raise BrowserError(
                BrowserErrorCode.NOT_LAUNCHED,
                "Browser is not launched. Call launch() first.",
                operation="lifecycle.context",
                recoverable=True,
            )
        return self._context

    @property
    def crash_count(self) -> int:
        return len(self._crash_events)

    async def launch(self) -> Any:
        """Launch Chromium once and reuse the same process for later operations.

        If ``config.cdp_ws_url`` is set, connects to an existing browser
        instance via CDP instead of launching a new one. This enables the
        frontend UI and AI agent to share the same Chromium process.
        """
        if self._launched and self._context is not None:
            return self._context
        import os
        from pathlib import Path

        # If a CDP WebSocket URL is provided, connect to an existing browser
        # instead of launching a new one.
        cdp_ws_url = self.config.cdp_ws_url
        if cdp_ws_url:
            return await self._connect_over_cdp(cdp_ws_url)

        if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            local_app_data = os.environ.get("LOCALAPPDATA")
            candidates = []
            if local_app_data:
                candidates.append(Path(local_app_data) / "ms-playwright")
            candidates.append(Path.home() / "AppData" / "Local" / "ms-playwright")
            for candidate in candidates:
                if candidate.exists():
                    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(candidate)
                    break
        try:
            from patchright.async_api import async_playwright
        except ImportError as exc:  # pragma: no cover - depends on env
            raise BrowserError(
                BrowserErrorCode.LAUNCH_FAILED,
                "Patchright is not installed. Install it with `uv pip install patchright` and run `patchright install chromium`.",
                operation="lifecycle.launch",
                recoverable=False,
            ) from exc

        try:
            self._playwright_manager = async_playwright()
            self._playwright = await self._playwright_manager.__aenter__()
            chromium = self._playwright.chromium
            launch_kwargs = self._launch_kwargs()
            if self.config.user_data_dir is not None:
                user_dir = Path(self.config.user_data_dir)
                user_dir.parent.mkdir(parents=True, exist_ok=True)
                context_kwargs = {
                    "viewport": self.config.viewport,
                    "locale": self.config.locale,
                    "accept_downloads": True,
                    "user_data_dir": str(user_dir),
                }
                self._context = await chromium.launch_persistent_context(**context_kwargs, **launch_kwargs)
                self._browser = getattr(self._context, "browser", None)
                self._persistent = True
            else:
                self._browser = await chromium.launch(**launch_kwargs)
                self._context = await self._browser.new_context(
                    viewport=self.config.viewport,
                    locale=self.config.locale,
                    accept_downloads=True,
                )
                self._persistent = False
            self._cdp_attached = False
            self._attach_crash_listener()
            self._launched = True
            logger.info(
                "Patchright browser launched (persistent=%s, headless=%s)",
                self._persistent,
                self.config.headless,
            )
            return self._context
        except BrowserError:
            await self._cleanup_failed_launch()
            raise
        except Exception as exc:
            await self._cleanup_failed_launch()
            raise BrowserError(
                BrowserErrorCode.LAUNCH_FAILED,
                f"Could not launch Patchright Chromium: {exc}",
                operation="lifecycle.launch",
                recoverable=True,
            ) from exc

    async def _connect_over_cdp(self, cdp_ws_url: str) -> Any:
        """Connect to an existing browser instance via CDP WebSocket URL.

        This enables the frontend UI and AI agent to share the same Chromium
        process launched by the KRYTH Desktop Rust side.
        """
        try:
            from patchright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserError(
                BrowserErrorCode.LAUNCH_FAILED,
                "Patchright is not installed. Install it with `uv pip install patchright` and run `patchright install chromium`.",
                operation="lifecycle.connect_over_cdp",
                recoverable=False,
            ) from exc

        try:
            self._playwright_manager = async_playwright()
            self._playwright = await self._playwright_manager.__aenter__()
            chromium = self._playwright.chromium

            # Connect to existing browser via CDP
            self._browser = await chromium.connect_over_cdp(cdp_ws_url)

            # Get or create a browser context
            contexts = self._browser.contexts
            if contexts:
                self._context = contexts[0]
            else:
                self._context = await self._browser.new_context(
                    viewport=self.config.viewport,
                    locale=self.config.locale,
                    accept_downloads=True,
                )

            self._persistent = False
            self._cdp_attached = True
            self._attach_crash_listener()
            self._launched = True
            logger.info(
                "Patchright connected to existing browser via CDP: %s",
                cdp_ws_url,
            )
            return self._context
        except Exception as exc:
            await self._cleanup_failed_launch()
            raise BrowserError(
                BrowserErrorCode.LAUNCH_FAILED,
                f"Could not connect to CDP endpoint {cdp_ws_url}: {exc}",
                operation="lifecycle.connect_over_cdp",
                recoverable=True,
            ) from exc

    def _launch_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"headless": bool(self.config.headless)}
        if self.config.executable_path:
            kwargs["executable_path"] = self.config.executable_path
        if self.config.channel:
            kwargs["channel"] = self.config.channel
        if self.config.proxy:
            kwargs["proxy"] = dict(self.config.proxy)
        args = list(self.config.extra_args or [])
        if self.config.headless and not any(arg.startswith("--headless") for arg in args):
            # Background agent browser fallback never opens a visible window.
            args.append("--headless=new")
        if args:
            kwargs["args"] = args
        return kwargs

    def _attach_crash_listener(self) -> None:
        for target in (self._browser, self._context):
            if target is None or not hasattr(target, "on"):
                continue
            for event in ("close", "disconnected"):
                try:
                    target.on(
                        event,
                        lambda *_args, **_kwargs: self._record_crash("browser_closed"),
                    )
                except Exception:
                    pass

    def _record_crash(self, reason: str) -> None:
        if self._launched:
            self._crash_events.append(reason)
            self._launched = False
            logger.warning("Patchright browser closed or crashed: %s", reason)

    async def ensure_alive(self) -> Any:
        """Return the live context, relaunching once after a crash."""
        if self._launched and self._context is not None:
            try:
                if self._browser is not None and not self._persistent:
                    if not getattr(self._browser, "is_connected", lambda: True)():
                        self._record_crash("disconnected")
            except Exception:
                self._record_crash("health_check_failed")
        if not self._launched or self._context is None:
            if self._crash_events:
                logger.info("Recovering Patchright browser after crash")
            await self._teardown()
            await self.launch()
        return self._context

    async def _cleanup_failed_launch(self) -> None:
        await self._teardown()

    async def _teardown(self) -> None:
        context = self._context
        browser = self._browser
        persistent = self._persistent
        cdp_attached = self._cdp_attached
        self._context = None
        self._browser = None
        self._launched = False
        self._persistent = False
        self._cdp_attached = False
        if not cdp_attached:
            # A CDP-attached browser belongs to the desktop shell: never close
            # its (shared) context or browser process on teardown. Exiting the
            # Playwright manager below only disconnects the transport.
            try:
                if context is not None and persistent:
                    await context.close()
            except Exception:
                pass
            try:
                if browser is not None and not persistent:
                    await browser.close()
            except Exception:
                pass
        manager = self._playwright_manager
        self._playwright_manager = None
        self._playwright = None
        if manager is not None:
            try:
                await manager.__aexit__(None, None, None)
            except Exception:
                pass

    async def close(self) -> None:
        await self._teardown()
        self._crash_events.clear()

    async def shutdown(self) -> None:
        await self.close()
