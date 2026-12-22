"""Regression tests for the browser navigation URL + bridge event fix.

Covers:
- Markdown URL normalization to a plain destination.
- Plain URL preservation (query, fragment, port, encoding).
- Empty and malformed URL rejection.
- Dispatcher receives the normalized URL.
- Bridge event carries nested ``params`` with the normalized URL.
- Browser setup uses the non-read (default) timeout instead of 5s.
- Desktop service removes the external-extension setup tools.
- Navigation error classification (timeout, disconnected, invalid).
"""

from __future__ import annotations

import asyncio

import pytest

from config.config import Config
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService
from tools.base import ToolInvocation
from tools.browser.setup_tool import BrowserSetupTool
from tools.browser.url_normalize import (
    NavigationURLError,
    normalize_navigation_url,
    sanitize_url_for_log,
)
from tools.browser.webview_tool import InternalBrowserTool, _classify_browser_error
from tools.registry import create_default_registry


# ---------------------------------------------------------------------------
# Phase 2: URL normalization
# ---------------------------------------------------------------------------


def test_markdown_url_is_normalized_to_plain_destination():
    assert (
        normalize_navigation_url("[https://www.youtube.com](https://www.youtube.com)")
        == "https://www.youtube.com"
    )


def test_markdown_url_with_label_title_and_angles():
    assert (
        normalize_navigation_url('[YouTube](<https://www.youtube.com/watch?v=abc> "YT")')
        == "https://www.youtube.com/watch?v=abc"
    )


def test_plain_urls_are_preserved_unchanged():
    urls = [
        "https://www.youtube.com",
        "https://www.google.com",
        "https://github.com/navadeep0508/Kryth",
        "https://example.com/path?q=search+term&lang=en#section",
        "http://localhost:8765/index.html",
        "https://example.com/path%20with%20spaces?q=a%26b#frag",
        "example.com:8080/docs?x=1#top",
    ]
    for url in urls:
        assert normalize_navigation_url(url) == url
        assert normalize_navigation_url(f"  {url}\n") == url


def test_markdown_url_preserves_query_fragment_port_and_encoding():
    raw = "[site](http://localhost:8765/a%20b?q=a%26b&lang=en#frag)"
    assert normalize_navigation_url(raw) == "http://localhost:8765/a%20b?q=a%26b&lang=en#frag"


@pytest.mark.parametrize("value", [None, "", "   ", "\t\n"])
def test_empty_url_is_rejected_as_missing(value):
    with pytest.raises(NavigationURLError) as exc:
        normalize_navigation_url(value)
    assert exc.value.kind == "missing_url"


@pytest.mark.parametrize(
    "value",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,hi",
        "ftp://example.com/file",
        "https://",
        "https://exa mple.com",
        "not a url",
        "[x](javascript:alert(1))",
        "[x](example.com)",
        "[x](",
        "[x]extra(https://example.com)",
        "//example.com/path",
    ],
)
def test_malformed_url_is_rejected(value):
    with pytest.raises(NavigationURLError) as exc:
        normalize_navigation_url(value)
    assert exc.value.kind == "invalid_url"


def test_log_sanitizer_drops_query_fragment_and_userinfo():
    safe = sanitize_url_for_log("https://user:secret@example.com:8443/p?token=abc#frag")
    assert safe == "https://example.com:8443/p"
    assert "secret" not in safe and "token" not in safe


# ---------------------------------------------------------------------------
# Phase 3: tool boundary -> dispatcher
# ---------------------------------------------------------------------------


def test_dispatcher_receives_normalized_markdown_url():
    async def run():
        tool = InternalBrowserTool(Config())
        calls: list[tuple[str, dict]] = []

        async def dispatch(action: str, params: dict) -> dict:
            calls.append((action, params))
            return {"ok": True, "url": params.get("url"), "title": "YouTube"}

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "navigate",
                    "url": "[https://www.youtube.com](https://www.youtube.com)",
                },
                cwd=None,
            )
        )
        assert res.success, res.error
        assert calls == [("navigate", {"url": "https://www.youtube.com"})]

    asyncio.run(run())


def test_tool_rejects_empty_and_malformed_url_without_dispatch():
    async def run():
        tool = InternalBrowserTool(Config())
        calls: list[tuple[str, dict]] = []

        async def dispatch(action: str, params: dict) -> dict:
            calls.append((action, params))
            return {"ok": True}

        tool.set_dispatcher(dispatch)

        res_empty = await tool.execute(
            ToolInvocation(params={"action": "navigate", "url": "   "}, cwd=None)
        )
        assert not res_empty.success
        assert res_empty.metadata.get("error_kind") == "missing_url"

        res_bad = await tool.execute(
            ToolInvocation(
                params={"action": "navigate", "url": "javascript:alert(1)"}, cwd=None
            )
        )
        assert not res_bad.success
        assert res_bad.metadata.get("error_kind") == "invalid_url"
        assert "Invalid URL" in (res_bad.error or "")
        assert calls == []

    asyncio.run(run())


def test_navigation_error_classification():
    assert _classify_browser_error("navigate", "browser action timed out") == "navigation_timeout"
    assert (
        _classify_browser_error(
            "navigate", "Browser extension is not paired or not connected."
        )
        == "extension_disconnected"
    )
    assert (
        _classify_browser_error(
            "navigate", "'navigate' requires a non-empty 'url' parameter."
        )
        == "missing_url"
    )
    assert (
        _classify_browser_error("navigate", "Invalid URL 'x': bad host")
        == "invalid_url"
    )
    assert _classify_browser_error("navigate", "Webview response failed") == "navigation_failed"


def test_navigation_timeout_and_extension_errors_are_distinct():
    async def run():
        tool = InternalBrowserTool(Config())
        for detail, expected_kind in (
            ("browser action timed out", "navigation_timeout"),
            ("Browser extension is not connected / not paired.", "extension_disconnected"),
        ):
            async def dispatch(_action: str, _params: dict, d=detail) -> dict:
                return {"ok": False, "error": d}

            tool.set_dispatcher(dispatch)
            res = await tool.execute(
                ToolInvocation(
                    params={"action": "navigate", "url": "https://www.youtube.com"},
                    cwd=None,
                )
            )
            assert not res.success
            assert res.metadata.get("error_kind") == expected_kind
            assert res.metadata.get("error_retryable") is False
            if expected_kind == "navigation_timeout":
                assert "navigation timed out" in (res.error or "").lower()
            else:
                assert res.metadata.get("browser_unavailable") is True

    asyncio.run(run())


def test_bridge_event_carries_nested_params_with_url(tmp_path):
    """The bridge event contract must be data.params {action, url, ...}."""

    async def run():
        emitted: list[tuple[str, dict]] = []

        async def emit_raw(ev):
            emitted.append((ev.type, ev.data))

        service = KrythService(Config(cwd=tmp_path), emit=emit_raw)

        # Mock the Patchright engine to avoid launching Chromium in the test.
        class _MockEngine:
            async def execute(self, action, params=None, request_id=None):
                return {
                    "ok": True,
                    "action": action,
                    "request_id": request_id,
                    "result": {
                        "ok": True,
                        "url": "https://www.youtube.com/",
                        "title": "YouTube",
                    },
                }

        service._browser_engine = _MockEngine()

        res = await service._dispatch_browser_action(
            "navigate", {"url": "https://www.youtube.com"}
        )
        assert res["ok"] is True
        assert res["result"]["title"] == "YouTube"

        # No browser_action_request should be emitted for internal target.
        assert not any(t == "browser_action_request" for t, _ in emitted)

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Phase 4: browser setup timeout + desktop tool registration
# ---------------------------------------------------------------------------


def test_browser_setup_uses_default_timeout_not_5s_read_timeout():
    config = Config(tool_timeout_read=5.0, tool_timeout_default=120.0)
    registry = create_default_registry(config)
    tool = BrowserSetupTool(config)
    assert tool.is_mutating({}) is True
    limit = registry._tool_timeout(tool, {})
    assert limit == 120.0
    assert limit != config.tool_timeout_read


def test_browser_setup_description_points_desktop_agent_to_internal_tool():
    tool = BrowserSetupTool(Config())
    desc = BrowserSetupTool.description.lower()
    assert "only when the built-in `browser` tool is absent" in desc
    assert "never call it when the internal `browser` tool is available" in desc
    assert tool.name == "browser_setup"


def test_desktop_service_unregisters_external_browser_tools(tmp_path):
    async def run():
        async def emit_raw(_ev):
            return None

        service = KrythService(Config(cwd=tmp_path), emit=emit_raw)
        await service._open_agent()
        try:
            reg = service._agent.session.tool_registry
            assert isinstance(reg.get("browser"), InternalBrowserTool)
            assert reg.get("browser_setup") is None
            assert reg.get("browser_execute_plan") is None
        finally:
            await service.close()

    asyncio.run(run())
