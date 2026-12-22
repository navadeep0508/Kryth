"""PatchrightBrowserEngine — one managed browser engine for KRYTH automation.

The engine owns one Chromium process, one context, and a tab manager. Every
call goes through `execute(action, params, request_id)` and returns a typed,
structured result. Frames stream through `start_frames` with a bounded queue.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

from tools.browser.patchright_engine import capture, downloads, interaction, navigation
from tools.browser.patchright_engine.capture import FrameStreamer
from tools.browser.patchright_engine.config import BrowserConfig
from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode
from tools.browser.patchright_engine.lifecycle import BrowserLifecycle
from tools.browser.patchright_engine.tabs import TabManager
from tools.browser.patchright_engine.uploads import set_input_files

logger = logging.getLogger(__name__)

_SUPPORTED_ACTIONS = {
    "start",
    "status",
    "new_tab",
    "close_tab",
    "switch_tab",
    "list_tabs",
    "navigate",
    "back",
    "forward",
    "reload",
    "snapshot",
    "read_page",
    "accessibility",
    "page_state",
    "click",
    "type",
    "fill",
    "press",
    "select_option",
    "scroll",
    "evaluate",
    "wait",
    "wait_for",
    "verify",
    "screenshot",
    "capture_screenshot",
    "frame",
    "inspect_page",
    "inspect_element",
    "inspect_point",
    "clear_highlight",
    "upload_files",
    "download",
    "resize_viewport",
    "stop",
}


class PatchrightBrowserEngine:
    def __init__(self, config: BrowserConfig | None = None) -> None:
        self.config = config or BrowserConfig()
        self.lifecycle = BrowserLifecycle(self.config)
        self._tabs: TabManager | None = None
        self._lock = asyncio.Lock()
        self._streamer: FrameStreamer | None = None

    @property
    def tabs(self) -> TabManager:
        if self._tabs is None:
            raise BrowserError(
                BrowserErrorCode.NOT_LAUNCHED,
                "Browser is not started. Call start() first.",
                operation="engine.tabs",
                recoverable=True,
            )
        return self._tabs

    async def start(self) -> dict[str, Any]:
        async with self._lock:
            return await self._ensure_started()

    async def _ensure_started(self) -> dict[str, Any]:
        context = await self.lifecycle.ensure_alive()
        if self._tabs is None or getattr(self._tabs, "_context", None) is not context:
            self._tabs = TabManager(
                context,
                use_cdp_ids=self.lifecycle.cdp_attached,
                state_file=self.config.state_file,
            )
        # Adopt pages that exist outside this engine (the shell's shared
        # browser tabs) and drop pages that were closed there.
        await self._tabs.sync()
        return {
            "launched": self.lifecycle.launched,
            "tabs": len(await self._tabs.list_tabs()),
            "active_tab_id": self._tabs.active_id,
        }

    async def start_frames(
        self,
        on_frame: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> dict[str, Any]:
        """Begin throttled frame capture from the active tab."""
        await self.start()
        if self._streamer is not None and self._streamer.running:
            return {"streaming": True, "fps": self.config.frame_fps, "already_running": True}

        async def _page() -> Any:
            return self.tabs.active_page

        self._streamer = FrameStreamer(_page, on_frame, self.config)
        await self._streamer.start()
        return {"streaming": True, "fps": self.config.frame_fps, "max_queue": self.config.frame_max_queue}

    def pause_frames(self) -> None:
        if self._streamer is not None:
            self._streamer.pause()

    def resume_frames(self) -> None:
        if self._streamer is not None:
            self._streamer.resume()

    async def stop_frames(self) -> dict[str, Any]:
        streamer = self._streamer
        self._streamer = None
        stats: dict[str, Any] = {"captured": 0, "dropped": 0, "errors": 0}
        if streamer is not None:
            stats = {"captured": streamer.captured, "dropped": streamer.dropped, "errors": streamer.errors}
            await streamer.stop()
        return {"streaming": False, **stats}

    async def shutdown(self) -> None:
        await self.stop_frames()
        tabs = self._tabs
        self._tabs = None
        # A CDP-attached engine shares the shell's tabs: disconnect only, do
        # not close the user's pages (nor the shell-owned browser).
        if tabs is not None and not self.lifecycle.cdp_attached:
            await tabs.close_all()
        await self.lifecycle.shutdown()

    async def execute(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        params = dict(params or {})
        name = str(action or "").strip().lower()
        try:
            if name not in _SUPPORTED_ACTIONS:
                raise BrowserError(
                    BrowserErrorCode.ACTION_NOT_ALLOWED,
                    f"Unsupported browser action: '{action}'.",
                    operation=f"browser.{name}",
                    recoverable=False,
                )
            async with self._lock:
                result = await self._dispatch(name, params)
            return {
                "ok": True,
                "action": name,
                "request_id": request_id,
                "result": result,
            }
        except BrowserError as err:
            err.operation = err.operation or f"browser.{name}"
            err.request_id = request_id
            logger.info("Browser action failed: %s (%s)", err.code, err.message)
            return {"ok": False, "action": name, "request_id": request_id, **err.to_dict()}
        except Exception as exc:  # never swallow: convert to the standard shape
            logger.exception("Unexpected browser action failure: %s", name)
            err = BrowserError(
                BrowserErrorCode.ACTION_FAILED,
                f"{type(exc).__name__}: {exc}",
                operation=f"browser.{name}",
                request_id=request_id,
                recoverable=False,
            )
            return {"ok": False, "action": name, "request_id": request_id, **err.to_dict()}

    async def _dispatch(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "launched": self.lifecycle.launched,
                "tabs": len(await self._tabs.list_tabs()) if self._tabs else 0,
                "active_tab_id": self._tabs.active_id if self._tabs else None,
                "crashes": self.lifecycle.crash_count,
            }
        if action not in {"status", "start", "new_tab"} and not self.lifecycle.launched and self._tabs is None:
            raise BrowserError(
                BrowserErrorCode.NOT_LAUNCHED,
                "Browser is not started. Call start() first.",
                operation=f"browser.{action}",
                recoverable=True,
            )
        await self._ensure_started()
        tabs = self.tabs
        timeout = int(params.get("timeout_ms") or self.config.timeout_ms)

        if action == "start":
            started = await self._ensure_started()
            return {"launched": True, "active_tab_id": started["active_tab_id"]}
        if action == "new_tab":
            info = await tabs.new_tab(str(params.get("url") or "about:blank"))
            return {"tab": info, "active_tab_id": info["tab_id"]}
        if action == "close_tab":
            return await tabs.close_tab(params.get("tab_id"))
        if action == "switch_tab":
            return tabs.switch_tab(str(params.get("tab_id") or ""))
        if action == "list_tabs":
            return {"tabs": await tabs.list_tabs(), "active_tab_id": tabs.active_id}

        tab_id = params.get("tab_id")
        if action == "navigate":
            target_url = str(params.get("url") or "")
            navigation.validate_url(target_url)
            _, page = tabs.page_for(tab_id)
            state = await navigation.navigate(
                page,
                target_url,
                timeout_ms=int(params.get("timeout_ms") or self.config.navigation_timeout_ms),
            )
            tabs._persist()
            return {"tab_id": tab_id or tabs.active_id, **state}
        if action == "back":
            _, page = tabs.page_for(tab_id)
            return {"tab_id": tab_id or tabs.active_id, **(await navigation.back(page, timeout_ms=timeout))}
        if action == "forward":
            _, page = tabs.page_for(tab_id)
            return {"tab_id": tab_id or tabs.active_id, **(await navigation.forward(page, timeout_ms=timeout))}
        if action == "reload":
            _, page = tabs.page_for(tab_id)
            state = await navigation.reload(page, timeout_ms=int(params.get("timeout_ms") or self.config.navigation_timeout_ms))
            return {"tab_id": tab_id or tabs.active_id, **state}
        if action == "snapshot":
            _, page = tabs.page_for(tab_id)
            return await interaction.snapshot(page)
        if action == "read_page":
            _, page = tabs.page_for(tab_id)
            return await interaction.read_page(page)
        if action == "accessibility":
            _, page = tabs.page_for(tab_id)
            snap = await interaction.snapshot(page)
            text = "\n".join(str(line) for line in snap.get("lines", []))
            return {**snap, "text": text}
        if action == "page_state":
            _, page = tabs.page_for(tab_id)
            return await interaction.page_state_snapshot(page)
        if action == "wait":
            _, page = tabs.page_for(tab_id)
            return await interaction.wait(page, ms=int(params.get("ms") or 1000))
        if action == "wait_for":
            _, page = tabs.page_for(tab_id)
            return await interaction.wait_for(
                page,
                text=params.get("text"),
                selector=params.get("selector"),
                url_contains=params.get("url_contains"),
                timeout_ms=int(params.get("timeout_ms") or 5000),
            )
        if action == "verify":
            _, page = tabs.page_for(tab_id)
            return await interaction.verify(
                page,
                text=params.get("text"),
                selector=params.get("selector"),
                url_contains=params.get("url_contains"),
            )
        if action == "click":
            _, page = tabs.page_for(tab_id)
            x = params.get("x")
            y = params.get("y")
            if x is not None and y is not None and params.get("frame_width") and params.get("frame_height"):
                viewport = page.viewport_size or self.config.viewport
                x, y = interaction.map_frame_point(
                    float(x),
                    float(y),
                    frame_width=int(params["frame_width"]),
                    frame_height=int(params["frame_height"]),
                    viewport_width=int(viewport.get("width") or self.config.viewport_width),
                    viewport_height=int(viewport.get("height") or self.config.viewport_height),
                )
            return await interaction.click(
                page,
                selector=params.get("selector"),
                ref=params.get("ref"),
                timeout_ms=timeout,
                x=float(x) if x is not None else None,
                y=float(y) if y is not None else None,
            )
        if action in {"type", "fill"}:
            _, page = tabs.page_for(tab_id)
            typed = await interaction.type_text(
                page,
                text=str(params.get("text") or ""),
                selector=params.get("selector"),
                ref=params.get("ref"),
                clear=bool(params.get("clear", True)),
                timeout_ms=timeout,
            )
            if params.get("submit"):
                pressed = await interaction.press(
                    page, key="Enter", selector=params.get("selector"), ref=params.get("ref")
                )
                typed.update(pressed)
            typed["url"] = str(getattr(page, "url", "") or "")
            return typed
        if action == "select_option":
            _, page = tabs.page_for(tab_id)
            return await interaction.select_option(
                page,
                selector=params.get("selector"),
                ref=params.get("ref"),
                value=params.get("value"),
                timeout_ms=timeout,
            )
        if action == "press":
            _, page = tabs.page_for(tab_id)
            return await interaction.press(
                page, key=str(params.get("key") or ""), selector=params.get("selector"), ref=params.get("ref")
            )
        if action == "scroll":
            _, page = tabs.page_for(tab_id)
            direction = str(params.get("direction") or "").strip().lower()
            if direction in {"top", "bottom"}:
                script = (
                    "() => { window.scrollTo(0, 0); return {x: window.scrollX, y: window.scrollY}; }"
                    if direction == "top"
                    else "() => { window.scrollTo(0, document.documentElement.scrollHeight + 100000); return {x: window.scrollX, y: window.scrollY}; }"
                )
                value = await interaction.evaluate(page, script=script)
                return {"scrolled": True, "position": value.get("value"), "url": str(getattr(page, "url", "") or "")}
            delta_x = int(params.get("delta_x") or 0)
            delta_y = int(params.get("delta_y") or 0)
            if not delta_x and not delta_y:
                amount = abs(int(params.get("amount") or 480))
                if direction == "up":
                    delta_y = -amount
                elif direction == "left":
                    delta_x = -amount
                elif direction == "right":
                    delta_x = amount
                else:
                    delta_y = amount
            result = await interaction.scroll(page, delta_x=delta_x, delta_y=delta_y)
            result["url"] = str(getattr(page, "url", "") or "")
            return result
        if action == "evaluate":
            _, page = tabs.page_for(tab_id)
            return await interaction.evaluate(page, script=str(params.get("script") or ""))
        if action == "inspect_page":
            _, page = tabs.page_for(tab_id)
            return await interaction.inspect_page(page)
        if action == "inspect_element":
            _, page = tabs.page_for(tab_id)
            return await interaction.inspect_element(
                page,
                selector=params.get("selector"),
                ref=params.get("ref"),
                properties=params.get("properties"),
            )
        if action == "inspect_point":
            _, page = tabs.page_for(tab_id)
            return await interaction.inspect_point(
                page,
                x=float(params.get("x") or 0),
                y=float(params.get("y") or 0),
                frame_width=int(params.get("frame_width") or 0),
                frame_height=int(params.get("frame_height") or 0),
                viewport_width=int(params.get("viewport_width") or 0),
                viewport_height=int(params.get("viewport_height") or 0),
            )
        if action == "clear_highlight":
            _, page = tabs.page_for(tab_id)
            return await interaction.clear_highlight(page)
        if action == "screenshot":
            _, page = tabs.page_for(tab_id)
            return await capture.screenshot(page, timeout_ms=timeout)
        if action == "capture_screenshot":
            _, page = tabs.page_for(tab_id)
            base_dir = Path(self.config.downloads_dir) if self.config.downloads_dir else Path.cwd()
            output_dir = base_dir.parent / ".kryth-browser-captures"
            return await capture.capture_to_file(
                page,
                output_dir=output_dir,
                expected_width=int(params["expected_width"]) if params.get("expected_width") else None,
                expected_height=int(params["expected_height"]) if params.get("expected_height") else None,
                timeout_ms=timeout,
            )
        if action == "frame":
            _, page = tabs.page_for(tab_id)
            return await capture.capture_frame(
                page,
                quality=int(params.get("quality") or self.config.frame_quality),
                timeout_ms=timeout,
            )
        if action == "upload_files":
            _, page = tabs.page_for(tab_id)
            raw_paths = params.get("paths") or ([params["path"]] if params.get("path") else [])
            if isinstance(raw_paths, str):
                raw_paths = [raw_paths]
            roots = list(self.config.allowed_upload_roots)
            if params.get("workspace_dir") and not roots:
                roots = [Path(str(params["workspace_dir"]))]
            return await set_input_files(
                page,
                selector=str(params.get("selector") or ""),
                paths=raw_paths,
                allowed_roots=roots,
                timeout_ms=timeout,
            )
        if action == "download":
            _, page = tabs.page_for(tab_id)
            downloads_dir = Path(self.config.downloads_dir or (Path.cwd() / "kryth-downloads"))
            selector = params.get("selector")
            ref = params.get("ref")
            if not selector and not ref:
                raise BrowserError(
                    BrowserErrorCode.SELECTOR_NOT_FOUND,
                    "A download trigger selector or @eN ref is required.",
                    operation="browser.download",
                    recoverable=False,
                )
            target = selector or f'[data-kryth-ref="{ref}"]'

            async def trigger() -> None:
                await page.locator(target).first.click(timeout=timeout)

            return await downloads.download_after_action(
                page,
                downloads_dir=downloads_dir,
                trigger=trigger,
                filename=params.get("filename"),
                timeout_ms=int(params.get("download_timeout_ms") or 20_000),
            )
        if action == "resize_viewport":
            _, page = tabs.page_for(tab_id)
            width = int(params.get("width") or self.config.viewport_width)
            height = int(params.get("height") or self.config.viewport_height)
            width = max(320, min(3840, width))
            height = max(240, min(2160, height))
            await page.set_viewport_size({"width": width, "height": height})
            self.config.viewport_width = width
            self.config.viewport_height = height
            return {
                "tab_id": tab_id or tabs.active_id,
                "viewport_width": width,
                "viewport_height": height,
                "url": page.url,
            }
        if action == "stop":
            _, page = tabs.page_for(tab_id)
            try:
                await page.evaluate("window.stop()")
            except Exception:
                # window.stop may not be available on all pages; ignore.
                pass
            return {
                "tab_id": tab_id or tabs.active_id,
                "stopped": True,
                "url": page.url,
            }
        raise BrowserError(
            BrowserErrorCode.ACTION_NOT_ALLOWED,
            f"Unsupported browser action: '{action}'.",
            operation=f"browser.{action}",
            recoverable=False,
        )
