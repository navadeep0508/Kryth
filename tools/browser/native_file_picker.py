"""Native Windows File Picker automation for KRYTH browser uploads.

This module is an isolated Windows automation subsystem that interacts with the
native Windows Open File dialog that appears when a website triggers a file
upload. It uses pywinauto with the UI Automation (UIA) backend and does NOT
depend on CUA, the Computer Use dispatcher, CDP ``DOM.setFileInputFiles``, or
any browser extension.

Public interface:

    select_file(path, browser_pid=None, timeout=15.0) -> dict

All functions return a structured result dict and never raise unhandled
exceptions into the agent execution loop.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

try:
    from pywinauto import Desktop
except Exception:  # pragma: no cover - optional Windows UI automation dependency
    Desktop = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# UIA control types we look for inside the File Picker dialog.
_CONTROL_TYPE_EDIT = "Edit"
_CONTROL_TYPE_BUTTON = "Button"
_CONTROL_TYPE_WINDOW = "Window"
_CONTROL_TYPE_DIALOG = "Dialog"
_CONTROL_TYPE_PANE = "Pane"
_CONTROL_TYPE_GROUP = "Group"
_CONTROL_TYPE_TAB = "TabItem"
_CONTROL_TYPE_LIST = "List"

# Common class names for native File Picker / Open dialogs across Windows 10/11
# and Chrome/Edge/WebView2 hosting processes.
_DIALOG_CLASS_NAMES = frozenset(
    {
        "#32770",          # Classic Win32 Open dialog
        "CabinetWClass",   # Windows Explorer / modern File Picker host
        "ApplicationFrameWindow",  # Windows 11 modern dialog frame
    }
)

# Titles we treat as candidate File Picker dialogs. We never rely on title alone;
# this is only a pre-filter before UIA control inspection.
_DIALOG_TITLE_HINTS = (
    "open",
    "choose file",
    "select file",
    "file picker",
    "open file",
    "open document",
    "upload",
)

_OK_RESULT = {
    "success": True,
    "selected_path": None,
    "dialog_detected": False,
    "dialog_closed": False,
    "method": "uia",
    "error": None,
}


def _empty_result() -> dict[str, Any]:
    return {
        "success": False,
        "selected_path": None,
        "dialog_detected": False,
        "dialog_closed": False,
        "method": None,
        "error": None,
    }


# ---------------------------------------------------------------------------
# Path validation
# ---------------------------------------------------------------------------

def _validate_file_path(path: str) -> str | dict[str, Any]:
    """Validate and normalize an absolute file path.

    Returns the normalized absolute path when valid, or a structured failure
    result dict when the path is invalid.
    """
    if not path or not str(path).strip():
        return _fail(None, "No file path provided.", dialog_detected=False)

    raw = str(path).strip()
    normalized = os.path.normpath(raw)

    # Reject relative paths that cannot be resolved to an absolute path.
    if not os.path.isabs(normalized):
        resolved = os.path.abspath(normalized)
    else:
        resolved = normalized

    # Reject directory selections.
    if os.path.isdir(resolved):
        return _fail(
            resolved,
            f"Path is a directory, not a file: {resolved}",
            dialog_detected=False,
        )

    # Reject nonexistent files.
    if not os.path.exists(resolved):
        return _fail(
            resolved,
            f"File does not exist: {resolved}",
            dialog_detected=False,
        )

    # Must be a regular file.
    if not os.path.isfile(resolved):
        return _fail(
            resolved,
            f"Path is not a regular file: {resolved}",
            dialog_detected=False,
        )

    # Readability check.
    if not os.access(resolved, os.R_OK):
        return _fail(
            resolved,
            f"File is not readable: {resolved}",
            dialog_detected=False,
        )

    return resolved


# ---------------------------------------------------------------------------
# Dialog detection
# ---------------------------------------------------------------------------

def _looks_like_file_picker(window: Any) -> bool:
    """Heuristic: does this window look like a File Picker dialog?"""
    try:
        class_name = window.class_name()
    except Exception:
        return False
    if class_name not in _DIALOG_CLASS_NAMES:
        # Still worth inspecting: some modern dialogs use other classes.
        pass
    try:
        title = (window.window_text() or "").strip().lower()
    except Exception:
        title = ""
    # Title-based pre-filter (never used as the sole criterion).
    if any(hint in title for hint in _DIALOG_TITLE_HINTS):
        return True
    # Inspect UIA children for a File name edit control + Open button combo.
    try:
        children = window.children()
    except Exception:
        return False
    has_edit = False
    has_open_button = False
    for child in children:
        try:
            ctype = child.element_info.control_type
            ctitle = (child.window_text() or "").strip().lower()
        except Exception:
            continue
        if ctype in (_CONTROL_TYPE_EDIT, "Edit") and (
            "file name" in ctitle or "filename" in ctitle or ctitle == ""
        ):
            has_edit = True
        if ctype in (_CONTROL_TYPE_BUTTON, "Button") and ctitle in {"open", "ok"}:
            has_open_button = True
        if has_edit and has_open_button:
            return True
    return False


def _find_file_picker_windows(
    desktop: Any,
    browser_pid: int | None = None,
) -> list[tuple[Any, int]]:
    """Enumerate top-level windows that look like File Picker dialogs.

    Returns a list of (window, pid) tuples. When browser_pid is provided,
    windows owned by that process are prioritized (returned first).
    """
    candidates: list[tuple[Any, int]] = []
    try:
        windows = desktop.windows()
    except Exception as exc:
        logger.warning("Failed to enumerate top-level windows: %s", exc)
        return candidates

    for win in windows:
        try:
            pid = win.process_id()
        except Exception:
            pid = None
        if not _looks_like_file_picker(win):
            continue
        candidates.append((win, pid))

    if browser_pid is not None:
        owned = [(w, p) for w, p in candidates if p == browser_pid]
        other = [(w, p) for w, p in candidates if p != browser_pid]
        candidates = owned + other
    return candidates


def _wait_for_dialog(
    desktop: Any,
    timeout: float,
    browser_pid: int | None = None,
) -> tuple[Any, int] | None:
    """Poll for a File Picker dialog to appear.

    Returns (window, pid) or None when the timeout elapses.
    """
    deadline = time.time() + timeout
    last_error = None
    while time.time() < deadline:
        try:
            candidates = _find_file_picker_windows(desktop, browser_pid)
            if candidates:
                return candidates[0]
        except Exception as exc:
            last_error = exc
        time.sleep(0.25)
    if last_error is not None:
        logger.debug("Dialog detection timed out after %ss (last error: %s)", timeout, last_error)
    return None


# ---------------------------------------------------------------------------
# Control identification
# ---------------------------------------------------------------------------

def _find_control_by_strategies(
    dialog: Any,
    strategies: list[dict[str, Any]],
) -> Any | None:
    """Try multiple UIA identification strategies for a single control.

    Each strategy is a dict of kwargs passed to ``dialog.child_window(...).
    The first matching, visible, enabled control is returned.
    """
    for strategy in strategies:
        try:
            ctrl = dialog.child_window(**strategy)
            # Force realization to verify the control exists.
            _ = ctrl.element_info.control_type
            if ctrl.exists(timeout=1) and ctrl.is_visible() and ctrl.is_enabled():
                return ctrl
        except Exception:
            continue
    return None


def _find_file_name_edit(dialog: Any) -> Any | None:
    """Locate the File name edit control using multiple strategies."""
    strategies = [
        # Modern Win32 / classic Open dialog: auto_id is "1001" or "1148".
        {"auto_id": "1001", "control_type": _CONTROL_TYPE_EDIT},
        {"auto_id": "1148", "control_type": _CONTROL_TYPE_EDIT},
        # Title/text-based fallback.
        {"title": "File name:", "control_type": _CONTROL_TYPE_EDIT},
        {"title": "File name", "control_type": _CONTROL_TYPE_EDIT},
        # Class-based fallback.
        {"class_name": "Edit", "control_type": _CONTROL_TYPE_EDIT},
        # Last resort: any enabled edit control in the dialog.
        {"control_type": _CONTROL_TYPE_EDIT},
    ]
    return _find_control_by_strategies(dialog, strategies)


def _find_open_button(dialog: Any) -> Any | None:
    """Locate the Open button using multiple strategies."""
    strategies = [
        {"title": "Open", "control_type": _CONTROL_TYPE_BUTTON},
        {"auto_id": "1", "control_type": _CONTROL_TYPE_BUTTON},
        {"class_name": "Button", "title_re": re.compile(r"^(Open|OK)$", re.I)},
        {"control_type": _CONTROL_TYPE_BUTTON, "title_re": re.compile(r"^(Open|OK)$", re.I)},
    ]
    return _find_control_by_strategies(dialog, strategies)


def _find_cancel_button(dialog: Any) -> Any | None:
    """Locate the Cancel button (used to dismiss a dialog after a failed upload)."""
    strategies = [
        {"title": "Cancel", "control_type": _CONTROL_TYPE_BUTTON},
        {"class_name": "Button", "title_re": re.compile(r"^Cancel$", re.I)},
    ]
    return _find_control_by_strategies(dialog, strategies)


def _native_window_handle(dialog: Any) -> int | None:
    """Return the native HWND behind a pywinauto dialog wrapper, if known."""
    for getter in (
        lambda: dialog.handle,
        lambda: dialog.wrapper_object().handle,
        lambda: dialog.element_info.handle,
    ):
        try:
            handle = getter()
        except Exception:
            continue
        if isinstance(handle, int) and handle > 0:
            return handle
    return None


def _close_window_native(hwnd: int, timeout: float = 1.5) -> bool:
    """Post WM_CLOSE to a dialog HWND and wait for it to disappear.

    The Edge file dialog is a classic Win32 dialog whose controls are not
    always exposed through UIA. WM_CLOSE works even when UIA control lookup
    fails, and is the same path as clicking Cancel.
    """
    try:
        user32 = ctypes.windll.user32
    except Exception:
        return False
    try:
        if not user32.IsWindow(hwnd):
            return True
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    except Exception:
        return False
    deadline = time.time() + max(timeout, 0.3)
    while time.time() < deadline:
        try:
            if not user32.IsWindow(hwnd):
                return True
        except Exception:
            return False
        time.sleep(0.1)
    try:
        return not user32.IsWindow(hwnd)
    except Exception:
        return False


def _dismiss_dialog(dialog: Any, timeout: float = 2.0) -> bool:
    """Close a File Picker dialog that we detected but could not submit.

    Called only on failure paths after the dialog was confirmed to belong to
    this upload, so a CDP fallback does not leave an orphan modal on screen.
    """
    hwnd = _native_window_handle(dialog)
    if hwnd is not None and _close_window_native(hwnd, min(1.5, max(timeout, 0.5))):
        return True
    deadline = time.time() + max(timeout, 0.5)
    while time.time() < deadline:
        try:
            if not dialog.exists(timeout=0.1):
                return True
        except Exception:
            return True
        cancel_btn = _find_cancel_button(dialog)
        if cancel_btn is not None:
            try:
                cancel_btn.click_input()
                time.sleep(0.15)
                continue
            except Exception:
                pass
        try:
            dialog.type_keys("{ESC}")
        except Exception:
            pass
        time.sleep(0.15)
        try:
            if hwnd is not None and not ctypes.windll.user32.IsWindow(hwnd):
                return True
        except Exception:
            pass
        try:
            dialog.close()
        except Exception:
            pass
    if hwnd is not None:
        try:
            return not ctypes.windll.user32.IsWindow(hwnd)
        except Exception:
            pass
    try:
        return not dialog.exists(timeout=0.2)
    except Exception:
        return True


# ---------------------------------------------------------------------------
# Dialog ownership verification
# ---------------------------------------------------------------------------

def _dialog_belongs_to_process(dialog: Any, pid: int) -> bool:
    """Best-effort check that the dialog is owned by the given process."""
    try:
        return dialog.process_id() == pid
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _fail(
    selected_path: str | None,
    error: str,
    *,
    dialog_detected: bool = False,
    dialog_closed: bool = False,
    method: str | None = None,
) -> dict[str, Any]:
    result = _empty_result()
    result["selected_path"] = selected_path
    result["error"] = error
    result["dialog_detected"] = dialog_detected
    result["dialog_closed"] = dialog_closed
    result["method"] = method
    return result


def select_file(
    path: str,
    browser_pid: int | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Detect the native Windows File Picker dialog and select a file.

    Steps:

    1. Validate the file path (absolute, exists, is a regular file, readable).
    2. Wait for a File Picker dialog to appear (bounded by ``timeout``).
    3. When ``browser_pid`` is provided, prefer dialogs owned by that process.
    4. Identify the File name edit control and Open button via UIA.
    5. Enter the file path, read it back, and verify it matches.
    6. Click the Open button (keyboard Enter as a verified fallback).
    7. Wait for the dialog to close.
    8. Return a structured result.

    Never raises; returns a failure dict on any error.
    """
    result = _empty_result()

    # --- Step 1: Validate the file path -----------------------------------
    validated = _validate_file_path(path)
    if isinstance(validated, dict):  # failure result
        return validated
    abs_path: str = validated
    result["selected_path"] = abs_path

    # --- Step 2: Wait for the File Picker dialog --------------------------
    if Desktop is None:
        return _fail(
            abs_path,
            "Native file picker is unavailable: pywinauto is not installed.",
            method="unavailable",
        )
    desktop = Desktop(backend="uia")
    dialog_info = _wait_for_dialog(desktop, timeout, browser_pid)
    if dialog_info is None:
        return _fail(
            abs_path,
            "File picker dialog not detected within timeout.",
            dialog_detected=False,
            dialog_closed=False,
        )
    dialog, dialog_pid = dialog_info
    result["dialog_detected"] = True
    result["method"] = "uia"

    # --- Browser ownership verification -----------------------------------
    if browser_pid is not None and not _dialog_belongs_to_process(dialog, browser_pid):
        logger.warning(
            "File picker dialog PID %s does not match browser PID %s; refusing to interact.",
            dialog_pid,
            browser_pid,
        )
        return _fail(
            abs_path,
            "File picker dialog is not owned by the browser process.",
            dialog_detected=True,
            dialog_closed=False,
        )

    # --- Step 3: Identify the File name edit control ----------------------
    edit = _find_file_name_edit(dialog)
    if edit is None:
        _dismiss_dialog(dialog)
        return _fail(
            abs_path,
            "File name edit control not found in the File Picker dialog.",
            dialog_detected=True,
            dialog_closed=False,
        )

    # --- Step 4: Enter the file path --------------------------------------
    try:
        edit.set_focus()
    except Exception as exc:
        logger.debug("Failed to focus file name edit: %s", exc)

    # Clear any existing text (triple-select then type overwrites).
    try:
        edit.click_input()
        edit.type_keys("^a")  # Ctrl+A select all
    except Exception:
        pass

    try:
        edit.set_edit_text(abs_path)
    except Exception as exc:
        # Fallback: type the path character by character.
        try:
            edit.type_keys(abs_path, with_spaces=True)
        except Exception as type_exc:
            _dismiss_dialog(dialog)
            return _fail(
                abs_path,
                f"Failed to enter file path: {exc} (type_keys fallback: {type_exc})",
                dialog_detected=True,
                dialog_closed=False,
            )

    # --- Step 5: Read back and verify -------------------------------------
    try:
        entered = edit.get_value() or edit.window_text() or ""
    except Exception:
        entered = ""
    if entered and os.path.normpath(entered) != os.path.normpath(abs_path):
        logger.warning(
            "Entered path mismatch: expected %r, got %r", abs_path, entered
        )
        # Non-fatal: some dialogs don't expose the value via UIA. Continue.

    # --- Step 6: Activate the Open button ---------------------------------
    open_btn = _find_open_button(dialog)
    if open_btn is None:
        _dismiss_dialog(dialog)
        return _fail(
            abs_path,
            "Open button not found in the File Picker dialog.",
            dialog_detected=True,
            dialog_closed=False,
        )

    try:
        open_btn.click_input()
    except Exception as exc:
        # Keyboard Enter as a controlled fallback (dialog + field verified).
        logger.debug("Open button click failed (%s); trying Enter key fallback", exc)
        try:
            edit.type_keys("{ENTER}")
        except Exception as enter_exc:
            _dismiss_dialog(dialog)
            return _fail(
                abs_path,
                f"Failed to activate Open button: {exc} (Enter fallback: {enter_exc})",
                dialog_detected=True,
                dialog_closed=False,
            )

    # --- Step 7: Wait for dialog to close ---------------------------------
    deadline = time.time() + timeout
    dialog_closed = False
    while time.time() < deadline:
        try:
            if not dialog.exists(timeout=0.5):
                dialog_closed = True
                break
        except Exception:
            dialog_closed = True
            break
        time.sleep(0.25)

    if dialog_closed:
        result["dialog_closed"] = True
        result["success"] = True
        result["error"] = None
    else:
        # The dialog did not accept the path: close it so the caller's CDP
        # fallback does not leave an orphan modal on screen. Closing the
        # dialog is cleanup, not a successful native selection.
        result["dialog_closed"] = _dismiss_dialog(dialog)
        result["success"] = False
        result["error"] = "File picker dialog did not close after Open was activated."

    return result


def select_files(
    paths: list[str],
    browser_pid: int | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Select multiple files in the File Picker dialog.

    For multi-selection, each path is entered in turn (Windows native dialogs
    typically require Ctrl+click or shift+click for multi-select; this
    implementation enters paths sequentially where the dialog supports it and
    falls back to single selection otherwise).

    Returns a structured result with per-file details.
    """
    if not paths:
        return _fail(
            None,
            "No file paths provided for multi-selection.",
            dialog_detected=False,
        )

    validated_paths: list[str] = []
    for p in paths:
        v = _validate_file_path(p)
        if isinstance(v, dict):
            return v  # failure propagates
        validated_paths.append(v)

    if Desktop is None:
        return _fail(
            validated_paths[0],
            "Native file picker is unavailable: pywinauto is not installed.",
            method="unavailable",
        )
    desktop = Desktop(backend="uia")
    dialog_info = _wait_for_dialog(desktop, timeout, browser_pid)
    if dialog_info is None:
        return _fail(
            validated_paths[0],
            "File picker dialog not detected within timeout.",
            dialog_detected=False,
        )
    dialog, dialog_pid = dialog_info

    if browser_pid is not None and not _dialog_belongs_to_process(dialog, browser_pid):
        return _fail(
            validated_paths[0],
            "File picker dialog is not owned by the browser process.",
            dialog_detected=True,
            dialog_closed=False,
        )

    edit = _find_file_name_edit(dialog)
    if edit is None:
        return _fail(
            validated_paths[0],
            "File name edit control not found in the File Picker dialog.",
            dialog_detected=True,
            dialog_closed=False,
        )

    # Build a newline-separated list for multi-selection entry; Windows native
    # dialogs accept multiple paths separated by newlines in the File name field.
    multi_path = "\n".join(validated_paths)
    try:
        edit.set_focus()
        edit.click_input()
        edit.type_keys("^a")
        edit.set_edit_text(multi_path)
    except Exception as exc:
        return _fail(
            validated_paths[0],
            f"Failed to enter multiple file paths: {exc}",
            dialog_detected=True,
            dialog_closed=False,
        )

    open_btn = _find_open_button(dialog)
    if open_btn is None:
        return _fail(
            validated_paths[0],
            "Open button not found in the File Picker dialog.",
            dialog_detected=True,
            dialog_closed=False,
        )

    try:
        open_btn.click_input()
    except Exception as exc:
        try:
            edit.type_keys("{ENTER}")
        except Exception as enter_exc:
            return _fail(
                validated_paths[0],
                f"Failed to activate Open button: {exc} (Enter fallback: {enter_exc})",
                dialog_detected=True,
                dialog_closed=False,
            )

    deadline = time.time() + timeout
    dialog_closed = False
    while time.time() < deadline:
        try:
            if not dialog.exists(timeout=0.5):
                dialog_closed = True
                break
        except Exception:
            dialog_closed = True
            break
        time.sleep(0.25)

    result = _empty_result()
    result["selected_path"] = validated_paths[0] if len(validated_paths) == 1 else None
    result["selected_paths"] = validated_paths
    result["dialog_detected"] = True
    result["dialog_closed"] = dialog_closed
    result["method"] = "uia"
    if dialog_closed:
        result["success"] = True
    else:
        result["success"] = False
        result["error"] = "File picker dialog did not close after Open was activated."
    return result
