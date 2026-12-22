"""Screenshot and bounded frame-capture helpers for Patchright pages."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from typing import Any, Awaitable, Callable

from tools.browser.patchright_engine.config import BrowserConfig
from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode

logger = logging.getLogger(__name__)


async def screenshot(page: Any, *, timeout_ms: int = 15_000) -> dict[str, Any]:
    """Capture a full-resolution PNG screenshot.

    Returns the *actual* captured image dimensions (the viewport size at the
    moment of capture), not the CSS window.innerWidth/innerHeight which can
    diverge from the Chromium viewport and cause letterboxing on the frontend.
    """
    try:
        data = await page.screenshot(type="png", timeout=timeout_ms)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Screenshot capture failed: {exc}",
            operation="capture.screenshot",
            recoverable=True,
        ) from exc
    viewport = page.viewport_size
    width = int(viewport.get("width") or 0) if isinstance(viewport, dict) else 0
    height = int(viewport.get("height") or 0) if isinstance(viewport, dict) else 0
    return {
        "mime": "image/png",
        "bytes": len(data),
        "width": width,
        "height": height,
        "data_base64": base64.b64encode(data).decode("ascii"),
    }


async def capture_to_file(
    page: Any,
    *,
    output_dir: Path,
    expected_width: int | None = None,
    expected_height: int | None = None,
    timeout_ms: int = 15_000,
) -> dict[str, Any]:
    """Capture a real PNG file and report verified viewport metrics."""
    metrics: dict[str, Any] = {}
    try:
        metrics = await page.evaluate(
            """() => ({
                viewport_width: window.innerWidth || 0,
                viewport_height: window.innerHeight || 0,
                device_pixel_ratio: window.devicePixelRatio || 1,
                document_width: document.documentElement ? document.documentElement.scrollWidth : 0,
                document_height: document.documentElement ? document.documentElement.scrollHeight : 0,
                ready_state: document.readyState || '',
            })"""
        )
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Could not read viewport metrics: {exc}",
            operation="capture.metrics",
            recoverable=True,
        ) from exc
    if not isinstance(metrics, dict):
        metrics = {}
    viewport_w = int(metrics.get("viewport_width") or 0)
    viewport_h = int(metrics.get("viewport_height") or 0)
    if expected_width is not None and viewport_w != int(expected_width):
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Viewport width mismatch: expected {expected_width}, got {viewport_w}.",
            operation="capture.metrics",
            recoverable=True,
        )
    if expected_height is not None and viewport_h != int(expected_height):
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Viewport height mismatch: expected {expected_height}, got {viewport_h}.",
            operation="capture.metrics",
            recoverable=True,
        )
    try:
        data = await page.screenshot(type="png", timeout=timeout_ms)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Screenshot capture failed: {exc}",
            operation="capture.screenshot",
            recoverable=True,
        ) from exc
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp_ms = int(time.time() * 1000)
    path = output_dir / f"kryth-screenshot-{timestamp_ms}.png"
    try:
        path.write_bytes(data)
    except OSError as exc:
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Could not write screenshot file: {exc}",
            operation="capture.screenshot",
            recoverable=True,
        ) from exc
    return {
        "screenshot_path": str(path.resolve()),
        "screenshot_width": viewport_w,
        "screenshot_height": viewport_h,
        "screenshot_bytes": len(data),
        "capture_timestamp_ms": timestamp_ms,
        "viewport_width": viewport_w,
        "viewport_height": viewport_h,
        "device_pixel_ratio": metrics.get("device_pixel_ratio") or 1,
        "document_width": metrics.get("document_width") or 0,
        "document_height": metrics.get("document_height") or 0,
        "ready_state": metrics.get("ready_state") or "",
        "url": str(getattr(page, "url", "") or ""),
    }


async def viewport_size(page: Any) -> dict[str, int]:
    try:
        size = await page.evaluate(
            "() => ({ width: window.innerWidth || 0, height: window.innerHeight || 0 })"
        )
        return {"width": int(size.get("width") or 0), "height": int(size.get("height") or 0)}
    except Exception:
        return {"width": 0, "height": 0}


async def capture_frame(
    page: Any,
    *,
    quality: int = 60,
    timeout_ms: int = 10_000,
) -> dict[str, Any]:
    """Capture one compact JPEG frame for streaming to the React canvas/image."""
    clamped_quality = max(10, min(95, int(quality)))
    try:
        data = await page.screenshot(type="jpeg", quality=clamped_quality, timeout=timeout_ms)
    except Exception as exc:
        raise BrowserError(
            BrowserErrorCode.CAPTURE_FAILED,
            f"Frame capture failed: {exc}",
            operation="capture.frame",
            recoverable=True,
        ) from exc
    viewport = page.viewport_size
    width = int(viewport.get("width") or 0) if isinstance(viewport, dict) else 0
    height = int(viewport.get("height") or 0) if isinstance(viewport, dict) else 0
    return {
        "mime": "image/jpeg",
        "data_base64": base64.b64encode(data).decode("ascii"),
        "bytes": len(data),
        "width": width,
        "height": height,
        "url": getattr(page, "url", ""),
        "timestamp": time.time(),
    }


class FrameStreamer:
    """Throttled frame streamer with a bounded queue and pause/resume.

    One background task captures at `config.frame_fps`. At most
    `config.frame_max_queue` frames wait for the consumer; older frames are
    dropped so memory stays constant. Capture stops while paused.
    """

    def __init__(
        self,
        page_getter: Callable[[], Awaitable[Any]],
        on_frame: Callable[[dict[str, Any]], Awaitable[None]],
        config: BrowserConfig,
    ) -> None:
        self._page_getter = page_getter
        self._on_frame = on_frame
        self._config = config
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max(1, config.frame_max_queue))
        self._task: asyncio.Task[None] | None = None
        self._paused = False
        self._stopped = False
        self.captured = 0
        self.dropped = 0
        self.errors = 0

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done() and not self._stopped

    def pause(self) -> None:
        self._paused = True
        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    def resume(self) -> None:
        self._paused = False

    async def start(self) -> None:
        if self.running:
            return
        self._stopped = False
        self._task = asyncio.create_task(self._run(), name="kryth-frame-streamer")

    def _push(self, frame: dict[str, Any]) -> None:
        if self._paused:
            return
        if self._queue.full():
            try:
                self._queue.get_nowait()
                self.dropped += 1
            except asyncio.QueueEmpty:
                pass
        try:
            self._queue.put_nowait(frame)
        except asyncio.QueueFull:
            self.dropped += 1

    async def _run(self) -> None:
        interval = 1.0 / max(0.5, float(self._config.frame_fps))
        producer = asyncio.create_task(self._produce(interval), name="kryth-frame-producer")
        try:
            while not self._stopped:
                frame = await self._queue.get()
                if self._paused:
                    continue
                try:
                    await self._on_frame(frame)
                except Exception:
                    self.errors += 1
                    logger.debug("Frame consumer raised", exc_info=True)
        except asyncio.CancelledError:
            pass
        finally:
            producer.cancel()
            try:
                await producer
            except (asyncio.CancelledError, Exception):
                pass

    async def _produce(self, interval: float) -> None:
        last = 0.0
        while not self._stopped:
            await asyncio.sleep(interval)
            if self._paused:
                continue
            now = time.monotonic()
            if now - last < interval:
                continue
            last = now
            try:
                page = await self._page_getter()
                frame = await capture_frame(page, quality=self._config.frame_quality)
                self._push(frame)
                self.captured += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                self.errors += 1

    async def stop(self) -> None:
        self._stopped = True
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
