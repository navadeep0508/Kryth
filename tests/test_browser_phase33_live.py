"""Live Phase 3.3 browser checks.

These tests are NOT mocks of the browser:

* a real ``KrythService`` emits lifecycle events,
* a real localhost WebSocket client plays the desktop UI,
* a real Chromium page (Playwright) loads ``kryth-local-test-site`` over HTTP
  and is actually clicked.

The only scripted part is the *planner*: a fixed action list replaces the LLM,
so the run is deterministic. Everything between the plan and the page is the
production code path.

They are skipped unless ``KRYTH_LIVE=1`` is set because they need Playwright
and a real browser install.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from config.config import Config
from kryth.bridge.protocol import parse_command
from kryth.bridge.service import KrythService
from tools.browser.autonomous_executor import BrowserAutonomousExecutor
from tools.browser.interaction_request import BrowserInteractionRegistry
from tools.browser.permission_manager import BrowserPermissionManager
from tools.browser.task_state import BrowserTaskManager

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("KRYTH_LIVE") != "1",
        reason="live browser checks need KRYTH_LIVE=1 and Playwright Chromium",
    ),
]

SITE_DIR = Path(__file__).resolve().parents[1] / "kryth-local-test-site"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:  # noqa: D401 - silence access log
        return


@pytest.fixture()
def live_site():
    handler = partial(_QuietHandler, directory=str(SITE_DIR))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


class BrowserHost:
    """Real Chromium, confined to one thread because Playwright sync is not thread-safe."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._cm = None
        self._pw = None
        self._browser = None
        self.page = None
        self.calls: list[dict[str, Any]] = []

    def _start_sync(self) -> None:
        from playwright.sync_api import sync_playwright

        self._cm = sync_playwright()
        self._pw = self._cm.start()
        self._browser = self._pw.chromium.launch(headless=True)
        self.page = self._browser.new_page()

    def stop(self) -> None:
        try:
            self._pool.submit(self._stop_sync).result(timeout=30)
        except Exception:
            pass
        self._pool.shutdown(wait=False)

    def _stop_sync(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            if self._pw is not None:
                self._pw.stop()

    async def _in_thread(self, fn: Callable[..., Any], **kwargs: Any) -> Any:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, partial(fn, **kwargs))

    # ---- operations (each runs on the Playwright thread) ----
    def _state(self) -> dict[str, Any]:
        return {
            "ok": True,
            "url": self.page.url,
            "title": self.page.title(),
            "tab_id": "tab-live-1",
            "outcome": "acknowledged",
        }

    def _goto(self, url: str) -> dict[str, Any]:
        self.calls.append({"action": "navigate", "url": url})
        self.page.goto(url, wait_until="load")
        return self._state()

    def _click(
        self, selector: str, *, fill: dict[str, str] | None = None, label: str = "click"
    ) -> dict[str, Any]:
        self.calls.append({"action": label, "selector": selector, "fill": fill or {}})
        for sel, value in (fill or {}).items():
            self.page.fill(sel, value)
        self.page.click(selector)
        try:
            self.page.wait_for_load_state("load", timeout=3000)
        except Exception:
            pass
        return self._state()

    def _text(self) -> str:
        return self.page.inner_text("body")

    async def execute(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "navigate":
            return await self._in_thread(self._goto, url=str(params.get("url")))
        if action == "click":
            selector = str(params.get("selector"))
            fill = {"#name-input": "Ada", "#email-input": "ada@example.test"} if selector == "#go-btn" else None
            return await self._in_thread(self._click, selector=selector, fill=fill)
        if action == "purchase":
            return await self._in_thread(
                self._click, selector=str(params.get("selector")), label="purchase"
            )
        raise AssertionError(f"unsupported live action: {action}")

    async def observe(self, _task: Any) -> dict[str, Any]:
        state = await self._in_thread(self._state)
        state["text"] = await self._in_thread(self._text)
        return state

    async def text(self) -> str:
        return await self._in_thread(self._text)


class FakeDesktopUI:
    """Plays the desktop renderer: records events and sends commands."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.ws = None

    async def send(self, message: dict[str, Any]) -> None:
        assert self.ws is not None
        await self.ws.send(json.dumps(message))

    async def on_event(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [str(e.get("type")) for e in self.events]


async def _build_U(ui: FakeDesktopUI, tmp_path: Path):
    """Create the real service, executor and browser, and connect the UI client."""
    events_seen: list[Any] = []
    clients: set[Any] = set()

    async def emit_raw(event: Any) -> None:
        events_seen.append(event)
        raw = event.to_json()
        for client in list(clients):
            await client.send(raw)

    service = KrythService(Config(cwd=tmp_path), emit=emit_raw)

    async def handler(ws: Any) -> None:
        clients.add(ws)
        try:
            async for raw in ws:
                await service.handle_command(parse_command(raw))
        finally:
            clients.discard(ws)

    server = await serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    ws = await connect(f"ws://127.0.0.1:{port}")
    ui.ws = ws

    async def consume() -> None:
        try:
            async for raw in ws:
                await ui.on_event(json.loads(raw))
        except Exception:
            pass

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0.05)

    manager = BrowserTaskManager(tmp_path / "bt-checkpoints")
    registry = BrowserInteractionRegistry()
    registry.set_emitter(service._emit_browser_event)
    permissions = BrowserPermissionManager()
    permissions.set_confirmation_callback(service._browser_confirm_permission)
    browser = BrowserHost()
    await browser._in_thread(browser._start_sync)
    executor = BrowserAutonomousExecutor(
        task_manager=manager,
        permission_manager=permissions,
        interaction_registry=registry,
        browser_tool=SimpleNamespace(set_paused=lambda _v: None),
        emit=service._emit_browser_event,
    )
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            browser_autonomous_executor=executor,
            browser_interaction_registry=registry,
            browser_task_manager=manager,
        )
    )

    @asynccontextmanager
    async def _ctx():
        try:
            yield SimpleNamespace(
                service=service,
                ws=ws,
                ui=ui,
                executor=executor,
                browser=browser,
                manager=manager,
                events=events_seen,
            )
        finally:
            consumer.cancel()
            await ws.close()
            server.close()
            await server.wait_closed()
            await browser._in_thread(browser._stop_sync)

    return service, executor, browser, _ctx


def test_live_browser_click_executes_without_approval(live_site: str, tmp_path: Path) -> None:
    """Browser tasks run directly; the real click executes once with no approval event."""

    async def scenario() -> None:
        ui = FakeDesktopUI()
        _service, executor, browser, ctx = await _build_U(ui, tmp_path / "direct")
        steps = {"n": 0}

        async def plan(_task: Any, _observation: dict[str, Any]) -> dict[str, Any] | None:
            steps["n"] += 1
            if steps["n"] == 1:
                return {"action": "navigate", "params": {"url": f"{live_site}/index.html"}, "description": "Open form"}
            if steps["n"] == 2:
                return {
                    "action": "click",
                    "params": {"selector": "#go-btn"},
                    "description": "Submit the form",
                    "consequential": True,
                }
            return None

        async with ctx():
            result = await asyncio.wait_for(
                executor.run_task(
                    "Fill and submit the test form",
                    plan_fn=plan,
                    observe_fn=browser.observe,
                    execute_fn=browser.execute,
                ),
                timeout=60,
            )
            text = await browser.text()

        assert result.success is True, result
        assert "approval_request" not in ui.types()
        assert "browser_approval_required" not in ui.types()
        assert "confirm.html" in browser.page.url
        assert "Welcome, Ada!" in text
        clicks = [c for c in browser.calls if c["action"] == "click"]
        assert len(clicks) == 1

    asyncio.run(scenario())


def test_live_critical_purchase_runs_once_without_approval(live_site: str, tmp_path: Path) -> None:
    async def scenario() -> None:
        ui = FakeDesktopUI()
        _service, executor, browser, ctx = await _build_U(ui, tmp_path / "purchase")

        purchase = {
            "action": "purchase",
            "params": {"selector": "#purchase-btn"},
            "description": "Buy the fake item",
            "consequential": True,
        }
        steps = {"n": 0}

        async def plan(_task: Any, _observation: dict[str, Any]) -> dict[str, Any] | None:
            steps["n"] += 1
            if steps["n"] == 1:
                return {"action": "navigate", "params": {"url": f"{live_site}/index.html"}, "description": "Open shop"}
            if steps["n"] in (2, 3):
                return purchase  # the second one must be skipped, not re-run
            return None

        async with ctx():
            result = await asyncio.wait_for(
                executor.run_task(
                    "Buy the fake item",
                    plan_fn=plan,
                    observe_fn=browser.observe,
                    execute_fn=browser.execute,
                ),
                timeout=60,
            )
            text = await browser.text()

        assert result.success is True, result
        assert "approval_request" not in ui.types()
        assert "PURCHASE EXECUTED x1" in text
        assert len([c for c in browser.calls if c["action"] == "purchase"]) == 1

    asyncio.run(scenario())


