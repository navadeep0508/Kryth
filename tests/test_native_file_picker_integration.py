"""End-to-end integration tests for the native File Picker upload flow.

These tests mock the browser dispatcher (click) and pywinauto Desktop (dialog
detection + control interaction) to verify that the upload_file action in
webview_tool.py correctly routes through the native File Picker helper and
falls back to CDP when the native picker is unavailable.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.config import Config  # noqa: E402
from tools.base import ToolInvocation  # noqa: E402
from tools.browser.webview_tool import InternalBrowserTool  # noqa: E402


def _make_tool_with_dispatcher(dispatch_responses):
    """Build an InternalBrowserTool with a dispatcher that returns canned results."""
    tool = InternalBrowserTool(Config())

    call_log = []

    async def dispatcher(action: str, params: dict):
        call_log.append((action, dict(params)))
        for expected_action, response in dispatch_responses:
            if action == expected_action:
                return response
        return {"ok": False, "error": f"unhandled action: {action}"}

    tool.set_dispatcher(dispatcher)
    return tool, call_log


def _make_mock_dialog():
    """Build a mock File Picker dialog with edit + open button."""
    dialog = MagicMock()
    dialog.process_id.return_value = 1234
    dialog.exists.return_value = True

    # Simulate the dialog closing after Open is clicked: first exists() call
    # returns True (dialog present), subsequent calls return False (closed).
    exists_state = [True]

    def exists_side_effect(timeout=0.5):
        result = exists_state[0]
        exists_state[0] = False
        return result

    dialog.exists.side_effect = exists_side_effect
    dialog.window_text.return_value = "Open"

    edit = MagicMock()
    edit.exists.return_value = True
    edit.is_visible.return_value = True
    edit.is_enabled.return_value = True
    edit.element_info.control_type = "Edit"
    edit.get_value.return_value = ""
    edit.window_text.return_value = ""

    open_btn = MagicMock()
    open_btn.exists.return_value = True
    open_btn.is_visible.return_value = True
    open_btn.is_enabled.return_value = True
    open_btn.element_info.control_type = "Button"

    def child_window(**kwargs):
        title = kwargs.get("title", "") or ""
        auto_id = kwargs.get("auto_id", "")
        if "Open" in str(title) or auto_id == "1":
            return open_btn
        return edit

    dialog.child_window.side_effect = child_window
    dialog.children.return_value = [edit, open_btn]
    dialog.class_name.return_value = "#32770"

    return dialog


@pytest.mark.asyncio
async def test_upload_file_native_picker_success(tmp_path):
    """upload_file should succeed via the native File Picker helper."""
    f = tmp_path / "single.txt"
    f.write_text("hello world")

    tool, call_log = _make_tool_with_dispatcher([
        ("click", {"ok": True, "tab_id": "tab-1"}),
    ])

    with patch("tools.browser.native_file_picker.Desktop") as mock_desktop_class:
        mock_desktop = MagicMock()
        mock_desktop_class.return_value = mock_desktop
        mock_desktop.windows.return_value = [_make_mock_dialog()]

        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "upload_file",
                    "selector": "input#file",
                    "path": str(f),
                },
                cwd=tmp_path,
            )
        )

    assert res.success, f"upload_file failed: {res.error}"
    # Click was dispatched to trigger the dialog.
    assert ("click", {"selector": "input#file"}) in call_log
    # Metadata should mark native file picker usage.
    assert res.metadata.get("native_file_picker") is True
    assert res.metadata.get("browser_outcome") == "acknowledged"


@pytest.mark.asyncio
async def test_upload_file_native_picker_falls_back_to_cdp(tmp_path):
    """When the native picker finds no dialog, upload_file falls back to CDP."""
    f = tmp_path / "single.txt"
    f.write_text("hello world")

    tool, call_log = _make_tool_with_dispatcher([
        ("click", {"ok": True, "tab_id": "tab-1"}),
        ("upload_file", {"ok": True, "tab_id": "tab-1", "text": "File assigned."}),
    ])

    with patch("tools.browser.native_file_picker.Desktop") as mock_desktop_class:
        mock_desktop = MagicMock()
        mock_desktop_class.return_value = mock_desktop
        # No dialog windows -> native picker fails -> fall back to CDP.
        mock_desktop.windows.return_value = []

        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "upload_file",
                    "selector": "input#file",
                    "path": str(f),
                },
                cwd=tmp_path,
            )
        )

    assert res.success, f"upload_file CDP fallback failed: {res.error}"
    # Click attempted, then CDP upload_file dispatched.
    assert ("click", {"selector": "input#file"}) in call_log
    assert ("upload_file", {"selector": "input#file", "path": str(f)}) in call_log
    assert res.metadata.get("native_file_picker") is not True


@pytest.mark.asyncio
async def test_upload_file_click_fails_falls_back_to_cdp(tmp_path):
    """When the click to trigger the dialog fails, fall back to CDP."""
    f = tmp_path / "single.txt"
    f.write_text("hello world")

    tool, call_log = _make_tool_with_dispatcher([
        ("click", {"ok": False, "error": "element not found"}),
        ("upload_file", {"ok": True, "tab_id": "tab-1", "text": "File assigned."}),
    ])

    res = await tool.execute(
        ToolInvocation(
            params={
                "action": "upload_file",
                "selector": "input#file",
                "path": str(f),
            },
            cwd=tmp_path,
        )
    )

    assert res.success, f"upload_file CDP fallback failed: {res.error}"
    assert ("click", {"selector": "input#file"}) in call_log
    assert ("upload_file", {"selector": "input#file", "path": str(f)}) in call_log


@pytest.mark.asyncio
async def test_upload_file_no_dispatcher_unavailable(tmp_path):
    """Without a dispatcher, upload_file returns unavailable (no crash)."""
    f = tmp_path / "single.txt"
    f.write_text("hello world")

    tool = InternalBrowserTool(Config())
    # No dispatcher set.

    res = await tool.execute(
        ToolInvocation(
            params={
                "action": "upload_file",
                "selector": "input#file",
                "path": str(f),
            },
            cwd=tmp_path,
        )
    )

    assert not res.success
    assert "not connected" in (res.error or "").lower()


@pytest.mark.asyncio
async def test_upload_file_invalid_path_no_native_picker(tmp_path):
    """An invalid path should not reach the native picker (validated first)."""
    tool, call_log = _make_tool_with_dispatcher([
        ("click", {"ok": True, "tab_id": "tab-1"}),
        ("upload_file", {"ok": False, "error": "invalid file"}),
    ])

    res = await tool.execute(
        ToolInvocation(
            params={
                "action": "upload_file",
                "selector": "input#file",
                "path": "C:/nonexistent/file.txt",
            },
            cwd=tmp_path,
        )
    )

    assert not res.success
    # Native picker validates and rejects the path; CDP fallback also fails.
    assert "invalid file" in (res.error or "")
    # Click succeeded, native picker rejected the path, fell through to CDP.
    assert ("click", {"selector": "input#file"}) in call_log
    assert ("upload_file", {"selector": "input#file", "path": "C:/nonexistent/file.txt"}) in call_log


@pytest.mark.asyncio
async def test_upload_file_e_ref_selector_passed_through(tmp_path):
    """@eN element references should be passed through to the dispatcher
    (Rust resolves them via [data-kryth-ref] attribute selector)."""
    f = tmp_path / "single.txt"
    f.write_text("hello world")

    tool, call_log = _make_tool_with_dispatcher([
        ("click", {"ok": True, "tab_id": "tab-1"}),
        ("upload_file", {"ok": True, "tab_id": "tab-1", "text": "File assigned."}),
    ])

    with patch("tools.browser.native_file_picker.Desktop") as mock_desktop_class:
        mock_desktop = MagicMock()
        mock_desktop_class.return_value = mock_desktop
        # No dialog -> native picker fails -> fall back to CDP with @eN ref.
        mock_desktop.windows.return_value = []

        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "upload_file",
                    "selector": "@e3",
                    "path": str(f),
                },
                cwd=tmp_path,
            )
        )

    assert res.success, f"upload_file with @e3 failed: {res.error}"
    # The @e3 ref must be passed through unchanged to CDP (Rust converts it).
    assert ("click", {"selector": "@e3"}) in call_log
    assert ("upload_file", {"selector": "@e3", "path": str(f)}) in call_log


@pytest.mark.asyncio
async def test_upload_file_css_selector_still_works(tmp_path):
    """Plain CSS selectors continue to work alongside @eN refs."""
    f = tmp_path / "single.txt"
    f.write_text("hello world")

    tool, call_log = _make_tool_with_dispatcher([
        ("click", {"ok": True, "tab_id": "tab-1"}),
        ("upload_file", {"ok": True, "tab_id": "tab-1", "text": "File assigned."}),
    ])

    with patch("tools.browser.native_file_picker.Desktop") as mock_desktop_class:
        mock_desktop = MagicMock()
        mock_desktop_class.return_value = mock_desktop
        mock_desktop.windows.return_value = []

        res = await tool.execute(
            ToolInvocation(
                params={
                    "action": "upload_file",
                    "selector": "input[type=file]#singleFileUpload",
                    "path": str(f),
                },
                cwd=tmp_path,
            )
        )

    assert res.success, f"upload_file with CSS selector failed: {res.error}"
    assert ("click", {"selector": "input[type=file]#singleFileUpload"}) in call_log
    assert (
        "upload_file",
        {"selector": "input[type=file]#singleFileUpload", "path": str(f)},
    ) in call_log
