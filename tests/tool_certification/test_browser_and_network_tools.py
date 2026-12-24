"""Isolated, edge-case, and Workflow B tests for browser and network tools."""

from __future__ import annotations

import functools
import http.server
import socketserver
import threading
import time
from pathlib import Path

import pytest


class _ControlledHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/slow":
            time.sleep(3.5)
            body = b"<html><body><h1>Slow</h1></body></html>"
        else:
            body = (
                b"<!doctype html><html><head><title>Cert Page</title></head>"
                b"<body><h1>KRYTH Browser Cert</h1>"
                b"<p id='status'>initial</p>"
                b"<button id='btn' onclick=\"document.getElementById('status').textContent='clicked'\">Run Action</button>"
                b"</body></html>"
            )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


@pytest.fixture
def controlled_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ControlledHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_fetch_and_search_tools(controlled_server: str, cert_harness) -> None:
    _, _, call = cert_harness

    # Positive fetch against controlled local server
    ok_fetch = await call("fetch", {"url": controlled_server, "timeout": 5})
    assert ok_fetch.success, ok_fetch.error
    assert "KRYTH Browser Cert" in ok_fetch.output

    # Negative fetch: invalid URL & unreachable port
    bad_fetch = await call("fetch", {"url": "not-a-valid-url", "timeout": 2})
    assert not bad_fetch.success

    timeout_fetch = await call("fetch", {"url": f"{controlled_server}/slow", "timeout": 1})
    assert not timeout_fetch.success

    # Search tool (verify schema & execution; network/rate-limit may return results or structured error)
    s_res = await call("search", {"query": "python pytest documentation", "max_results": 2})
    assert isinstance(s_res.output, str)
    if not s_res.success:
        assert s_res.error


@pytest.mark.asyncio
async def test_browser_actions_workflow_b_and_cleanup(
    controlled_server: str, cert_workspace: Path, cert_harness
) -> None:
    _, _, call = cert_harness

    # 1. Navigate to controlled page
    nav = await call("browser", {"action": "navigate", "url": controlled_server})
    if not nav.success and (
        nav.metadata.get("browser_unavailable")
        or "no-active-tab" in (nav.error or "").lower()
        or "not connected" in (nav.error or "").lower()
        or "unavailable" in (nav.error or "").lower()
        or "patchright" in (nav.error or "").lower()
    ):
        pytest.skip(f"Headless/WebView2 browser engine unavailable in pytest context: {nav.error}")

    assert nav.success, nav.error

    # 2. Snapshot
    snap = await call("browser", {"action": "snapshot"})
    assert snap.success, snap.error
    assert "KRYTH Browser Cert" in snap.output or "Run Action" in snap.output

    # 3. Get elements
    elems = await call("browser", {"action": "get_elements", "selector": "#btn"})
    assert elems.success, elems.error

    # 4. Accessibility tree & DOM probe
    ax = await call("browser", {"action": "get_accessibility_tree"})
    assert ax.success, ax.error

    probe = await call("browser", {"action": "probe_dom", "selector": "#status"})
    assert probe.success, probe.error

    # 5. Screenshot
    shot_path = str(cert_workspace / "cert_shot.png")
    shot = await call("browser", {"action": "screenshot", "path": shot_path})
    assert shot.success, shot.error

    # 6. Positive click on interactive element + verify resulting state
    clk = await call("browser", {"action": "click", "selector": "#btn"})
    assert clk.success, clk.error

    after_snap = await call("browser", {"action": "snapshot"})
    assert after_snap.success, after_snap.error
    assert "clicked" in after_snap.output

    # 7. Negative cases: missing element, invalid URL, navigation timeout
    miss_clk = await call("browser", {"action": "click", "selector": "#nonexistent_el_999"})
    assert not miss_clk.success

    bad_nav = await call("browser", {"action": "navigate", "url": "http://invalid.localhost.invalid:1/"})
    assert not bad_nav.success

    timeout_nav = await call(
        "browser",
        {"action": "navigate", "url": f"{controlled_server}/slow", "timeout_ms": 800},
    )
    assert not timeout_nav.success
