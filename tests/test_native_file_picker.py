"""Unit tests for the native Windows File Picker helper.

UI Automation is mocked so these tests run without a real File Picker dialog
and without requiring Windows GUI automation.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.browser.native_file_picker import (  # noqa: E402
    _fail,
    _find_control_by_strategies,
    _find_file_name_edit,
    _find_open_button,
    _looks_like_file_picker,
    _validate_file_path,
    select_file,
    select_files,
)

# ---------------------------------------------------------------------------
# Path validation
# ---------------------------------------------------------------------------


def test_validate_empty_path_rejected():
    result = _validate_file_path("")
    assert isinstance(result, dict)
    assert result["success"] is False
    assert "No file path" in result["error"]


def test_validate_whitespace_path_rejected():
    result = _validate_file_path("   ")
    assert isinstance(result, dict)
    assert result["success"] is False


def test_validate_nonexistent_file_rejected():
    result = _validate_file_path("C:/nonexistent/file.txt")
    assert isinstance(result, dict)
    assert result["success"] is False
    assert "does not exist" in result["error"]


def test_validate_directory_rejected():
    result = _validate_file_path("C:/Users")
    assert isinstance(result, dict)
    assert result["success"] is False
    assert "directory" in result["error"]


def test_validate_valid_file_accepted(tmp_path):
    f = tmp_path / "single.txt"
    f.write_text("hello")
    result = _validate_file_path(str(f))
    assert not isinstance(result, dict), f"expected path string, got {result}"
    assert os.path.isabs(result)
    assert result == os.path.normpath(str(f))


def test_validate_file_with_spaces(tmp_path):
    f = tmp_path / "test file with spaces.txt"
    f.write_text("x")
    result = _validate_file_path(str(f))
    assert not isinstance(result, dict)
    assert " " in result


def test_validate_unicode_filename(tmp_path):
    f = tmp_path / "tëst_文件.txt"
    f.write_text("x")
    result = _validate_file_path(str(f))
    assert not isinstance(result, dict)


def test_validate_nonexistent_relative_path_rejected():
    result = _validate_file_path("no/such/file.txt")
    assert isinstance(result, dict)
    assert result["success"] is False


# ---------------------------------------------------------------------------
# Structured result helpers
# ---------------------------------------------------------------------------


def test_empty_result_structure():
    from tools.browser.native_file_picker import _empty_result

    r = _empty_result()
    assert r["success"] is False
    assert r["selected_path"] is None
    assert r["dialog_detected"] is False
    assert r["dialog_closed"] is False
    assert r["method"] is None
    assert r["error"] is None


def test_fail_helper_structure():
    r = _fail("C:/x.txt", "boom", dialog_detected=True, dialog_closed=False, method="uia")
    assert r["success"] is False
    assert r["selected_path"] == "C:/x.txt"
    assert r["error"] == "boom"
    assert r["dialog_detected"] is True
    assert r["dialog_closed"] is False
    assert r["method"] == "uia"


# ---------------------------------------------------------------------------
# Dialog detection heuristics (mocked windows)
# ---------------------------------------------------------------------------


def _make_fake_window(class_name="#32770", title="Open", pid=1234, has_edit=True, has_open=True):
    win = MagicMock()
    win.class_name.return_value = class_name
    win.window_text.return_value = title
    win.process_id.return_value = pid
    win.children.return_value = []
    if has_edit:
        edit = MagicMock()
        edit.window_text.return_value = "File name:"
        edit.element_info.control_type = "Edit"
        win.children.return_value = [edit]
    if has_open:
        btn = MagicMock()
        btn.window_text.return_value = "Open"
        btn.element_info.control_type = "Button"
        children = list(win.children.return_value)
        children.append(btn)
        win.children.return_value = children
    return win


def test_looks_like_file_picker_classic_dialog():
    win = _make_fake_window(class_name="#32770", title="Open")
    assert _looks_like_file_picker(win) is True


def test_looks_like_file_picker_by_controls():
    # Non-standard class but has edit + open button children
    win = _make_fake_window(class_name="CustomDialog", title="", has_edit=True, has_open=True)
    assert _looks_like_file_picker(win) is True


def test_looks_like_file_picker_not_a_dialog():
    win = _make_fake_window(class_name="Chrome_WidgetWin_1", title="Hermes", has_edit=False, has_open=False)
    assert _looks_like_file_picker(win) is False


# ---------------------------------------------------------------------------
# Control identification strategies (mocked dialog)
# ---------------------------------------------------------------------------


def test_find_control_by_strategies_first_match():
    dialog = MagicMock()
    ctrl_a = MagicMock()
    ctrl_a.exists.return_value = True
    ctrl_a.is_visible.return_value = True
    ctrl_a.is_enabled.return_value = True
    ctrl_a.element_info.control_type = "Edit"

    ctrl_b = MagicMock()
    ctrl_b.exists.return_value = True
    ctrl_b.is_visible.return_value = True
    ctrl_b.is_enabled.return_value = True

    dialog.child_window.side_effect = [ctrl_a, ctrl_b]

    result = _find_control_by_strategies(dialog, [{"auto_id": "1"}, {"auto_id": "2"}])
    assert result is ctrl_a


def test_find_control_by_strategies_skips_disabled():
    dialog = MagicMock()
    disabled = MagicMock()
    disabled.exists.return_value = True
    disabled.is_visible.return_value = True
    disabled.is_enabled.return_value = False

    enabled = MagicMock()
    enabled.exists.return_value = True
    enabled.is_visible.return_value = True
    enabled.is_enabled.return_value = True

    dialog.child_window.side_effect = [disabled, enabled]
    result = _find_control_by_strategies(dialog, [{"auto_id": "1"}, {"auto_id": "2"}])
    assert result is enabled


def test_find_control_by_strategies_none_found():
    dialog = MagicMock()
    broken = MagicMock()
    broken.exists.side_effect = Exception("gone")
    dialog.child_window.return_value = broken
    result = _find_control_by_strategies(dialog, [{"auto_id": "1"}])
    assert result is None


# ---------------------------------------------------------------------------
# select_file: no dialog -> failure
# ---------------------------------------------------------------------------


@patch("tools.browser.native_file_picker.Desktop")
def test_select_file_no_dialog_detected(mock_desktop_class, tmp_path):
    f = tmp_path / "single.txt"
    f.write_text("hello")

    mock_desktop = MagicMock()
    mock_desktop_class.return_value = mock_desktop
    mock_desktop.windows.return_value = []  # no dialogs

    result = select_file(str(f), timeout=0.1)
    assert result["success"] is False
    assert result["dialog_detected"] is False
    assert result["dialog_closed"] is False
    assert "not detected" in result["error"]


@patch("tools.browser.native_file_picker.Desktop")
def test_select_file_nonexistent_path_no_dialog(mock_desktop_class):
    # Path validation happens before dialog detection, so Desktop should not
    # even be constructed for an invalid path.
    result = select_file("C:/nonexistent/file.txt", timeout=0.1)
    assert result["success"] is False
    assert result["dialog_detected"] is False
    mock_desktop_class.assert_not_called()


@patch("tools.browser.native_file_picker.Desktop")
def test_select_file_browser_pid_mismatch(mock_desktop_class, tmp_path):
    f = tmp_path / "single.txt"
    f.write_text("hello")

    mock_desktop = MagicMock()
    mock_desktop_class.return_value = mock_desktop

    dialog = _make_fake_window(class_name="#32770", title="Open", pid=9999)
    mock_desktop.windows.return_value = [dialog]

    result = select_file(str(f), browser_pid=1234, timeout=0.1)
    assert result["success"] is False
    assert result["dialog_detected"] is True
    assert "not owned by the browser process" in result["error"]


# ---------------------------------------------------------------------------
# select_files validation
# ---------------------------------------------------------------------------


def test_select_files_empty_list():
    result = select_files([])
    assert result["success"] is False
    assert result["dialog_detected"] is False
    assert "No file paths" in result["error"]


def test_select_files_nonexistent_path():
    result = select_files(["C:/nonexistent/a.txt", "C:/nonexistent/b.txt"])
    assert result["success"] is False
    assert result["dialog_detected"] is False
